from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, flash, g, session
from werkzeug.security import check_password_hash
from src.routes.helpers import login_required
from src.services import nutrition, tracking
from src.db import query_one, execute

bp = Blueprint("settings", __name__)


@bp.route("/settings")
@login_required
def settings_page():
    if not g.profile or not g.profile.get("onboarded"):
        return redirect(url_for("onboarding.onboarding"))
    uid = g.user["id"]
    preview = tracking.effective_targets(uid, g.profile)
    return render_template("onboarding.html", profile=g.profile, errors=[], edit_mode=True, preview=preview,
                           settings_mode=True)


@bp.route("/settings/delete", methods=["POST"])
@login_required
def delete_account():
    uid = g.user["id"]
    password = request.form.get("password") or ""
    user = query_one("SELECT password_hash FROM users WHERE id=?", (uid,))
    if not user or not check_password_hash(user["password_hash"], password):
        flash("Password was incorrect. Account was not deleted.", "error")
        return redirect(url_for("settings.settings_page"))
    if (request.form.get("confirm") or "").strip().upper() != "DELETE":
        flash("Type DELETE to confirm account deletion.", "error")
        return redirect(url_for("settings.settings_page"))
    execute("DELETE FROM users WHERE id=?", (uid,))
    session.clear()
    flash("Your account and all associated health data have been deleted.", "success")
    return redirect(url_for("auth.landing"))


@bp.route("/settings/units", methods=["GET", "POST"])
@login_required
def units_help():
    if request.method == "POST":
        if not g.profile or not g.profile.get("onboarded"):
            return redirect(url_for("onboarding.onboarding"))
        uid = g.user["id"]
        updated = []
        for key in ("katori_ml", "bowl_ml", "glass_ml"):
            raw = request.form.get(key)
            if raw is None or str(raw).strip() == "":
                continue
            try:
                val = float(raw)
            except (TypeError, ValueError):
                flash("Measure sizes must be numbers in millilitres.", "error")
                return redirect(url_for("settings.units_help"))
            if not (30 <= val <= 2000):
                flash("Measure sizes must be between 30 and 2000 ml.", "error")
                return redirect(url_for("settings.units_help"))
            updated.append((key, round(val)))
        if updated:
            sets = ", ".join(f"{k}=?" for k, _ in updated)
            execute(f"UPDATE profiles SET {sets}, updated_at=? WHERE user_id=?",
                    [v for _, v in updated] + [date.today().isoformat(), uid])
            flash("Your kitchen measures were updated. They apply to new logs.", "success")
        else:
            flash("No measure sizes were provided.", "info")
        return redirect(url_for("settings.units_help"))
    return render_template("units_help.html")
