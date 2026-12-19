from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from src.routes.helpers import onboarded_required
from src.services import exercise, tracking

bp = Blueprint("exercise", __name__)


def _body_weight(user_id: int, profile: dict) -> float:
    weight = tracking.latest_trend_weight(user_id) or profile.get("weight_kg")
    if not weight:
        raise ValueError("Add your current weight in your profile before logging exercise.")
    return float(weight)


@bp.route("/exercise", methods=["GET", "POST"])
@onboarded_required
def exercise_page():
    d = tracking.parse_date(request.values.get("date"), tracking.today())
    if d > tracking.today():
        d = tracking.today()
    error = None
    form_data = request.form if request.method == "POST" else {}

    if request.method == "POST":
        d = tracking.parse_date(request.form.get("log_date"), d)
        if d > tracking.today():
            d = tracking.today()
        try:
            exercise.add_entry(g.user["id"], _body_weight(g.user["id"], g.profile or {}), request.form)
        except ValueError as exc:
            error = str(exc)
        else:
            flash("Exercise logged. Calorie burn is an estimate and is shown separately from food calories.", "success")
            return redirect(url_for("exercise.exercise_page", date=d))

    summary = exercise.day_summary(g.user["id"], d)
    history = exercise.history(g.user["id"])
    if summary["entries"] and not any(day["log_date"] == d for day in history):
        history.append({"log_date": d, "entries": summary["entries"], "total_kcal": summary["total_kcal"]})
        history.sort(key=lambda day: day["log_date"], reverse=True)
    for day in history:
        day["date_label"] = date.fromisoformat(day["log_date"]).strftime("%A, %B %d, %Y")
    prev_d = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
    next_d = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    body_weight = tracking.latest_trend_weight(g.user["id"]) or (g.profile or {}).get("weight_kg")
    return render_template(
        "exercise.html", d=d, today=tracking.today(), prev_d=prev_d, next_d=next_d,
        summary=summary, history=history, body_weight=body_weight, error=error,
        walking_form=form_data if form_data.get("activity_type") == "walking" else {},
        strength_form=form_data if form_data.get("activity_type") == "strength" else {},
    ), 400 if error else 200


@bp.route("/exercise/<int:entry_id>/delete", methods=["POST"])
@onboarded_required
def delete_exercise(entry_id: int):
    log_date = tracking.parse_date(request.form.get("date"), tracking.today())
    if not exercise.delete_entry(g.user["id"], entry_id):
        abort(404)
    flash("Exercise entry deleted.", "info")
    return redirect(url_for("exercise.exercise_page", date=log_date))
