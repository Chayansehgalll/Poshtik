from flask import Blueprint, render_template, request, redirect, url_for, flash, g, jsonify
from src.routes.helpers import onboarded_required
from src.services import tracking
from src.db import execute, query_one

bp = Blueprint("weight", __name__)


@bp.route("/weight")
@onboarded_required
def weight_page():
    uid = g.user["id"]
    profile = g.profile
    selected_date = tracking.parse_date(request.args.get("date"), tracking.today())
    if selected_date > tracking.today():
        selected_date = tracking.today()
    selected_row = query_one("SELECT * FROM weight_logs WHERE user_id=? AND log_date=?",
                             (uid, selected_date))
    selected = dict(selected_row) if selected_row else None
    if selected:
        selected["waist_in"] = (tracking.cm_to_inches(selected["waist_cm"])
                                if selected["waist_cm"] is not None else None)
    logs = tracking.weight_logs(uid)
    trend_weight = tracking.latest_trend_weight(uid, logs)
    targets = tracking.effective_targets(uid, profile, trend_weight or profile.get("weight_kg"))
    overview = tracking.weight_overview(uid, profile, targets, logs=logs)
    if overview.get("waist_cm") is not None:
        overview["waist_in"] = tracking.cm_to_inches(overview["waist_cm"])
    logs = list(reversed(logs))[:60]
    for log in logs:
        log["waist_in"] = (tracking.cm_to_inches(log["waist_cm"])
                           if log["waist_cm"] is not None else None)
    return render_template("weight.html", overview=overview, logs=logs, targets=targets,
                           today=tracking.today(), selected_date=selected_date, selected=selected)


@bp.route("/weight", methods=["POST"])
@onboarded_required
def add_weight_form():
    uid = g.user["id"]
    f = request.form
    log_date = tracking.parse_date(f.get("log_date"), tracking.today())
    def num(k):
        v = (f.get(k) or "").strip()
        return float(v) if v else None
    try:
        waist_in = num("waist_in")
        waist_cm = tracking.inches_to_cm(waist_in) if waist_in is not None else None
        existing = query_one("SELECT id FROM weight_logs WHERE user_id=? AND log_date=?", (uid, log_date))
        save = tracking.update_weight if existing else tracking.add_weight
        save(uid, log_date, num("weight_kg"), waist_cm,
             num("body_fat_pct"), (f.get("notes") or "").strip()[:200] or None)
        flash("Measurement updated." if existing else "Measurement saved.", "success")
    except ValueError as e:
        flash(str(e), "error")
    return redirect(url_for("weight.weight_page", date=log_date))


@bp.route("/api/weight", methods=["POST"])
@onboarded_required
def add_weight_api():
    p = request.get_json(silent=True) or {}
    def num(k):
        v = p.get(k)
        if v in (None, ""):
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid {k}")
    try:
        waist_in, waist_cm = num("waist_in"), num("waist_cm")
        if waist_in is not None and waist_cm is not None:
            raise ValueError("Provide waist_in or waist_cm, not both")
        if waist_in is not None:
            waist_cm = tracking.inches_to_cm(waist_in)
        tracking.add_weight(g.user["id"], p.get("log_date"), num("weight_kg"), waist_cm,
                            num("body_fat_pct"), (p.get("notes") or "").strip()[:200] or None)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True})


@bp.route("/weight/<int:log_id>/delete", methods=["POST"])
@onboarded_required
def delete_weight(log_id):
    row = query_one("SELECT id, log_date FROM weight_logs WHERE id=? AND user_id=?", (log_id, g.user["id"]))
    if row:
        today_w = query_one("SELECT COALESCE(SUM(weight_kg),0) AS s FROM weight_logs WHERE user_id=? AND weight_kg IS NOT NULL AND id!=?",
                            (g.user["id"], log_id))
        execute("DELETE FROM weight_logs WHERE id=? AND user_id=?", (log_id, g.user["id"]))
        flash("Measurement deleted.", "success")
    return redirect(url_for("weight.weight_page"))
