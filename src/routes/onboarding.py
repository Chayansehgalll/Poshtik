import json
from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, flash, g
from src.db import execute, query_one, query
from src.routes.helpers import login_required
from src.services import nutrition, tracking

bp = Blueprint("onboarding", __name__)


def _f(v):
    try:
        v = str(v).strip()
        return float(v) if v != "" else None
    except (TypeError, ValueError):
        return None


def _parse_form(form) -> tuple[dict, list[str]]:
    errors = []
    dob = (form.get("dob") or "").strip() or None
    age_raw = _f(form.get("age"))
    age = nutrition.age_from_dob(dob, int(age_raw) if age_raw else None)
    if not dob and age_raw is None:
        errors.append("Enter your date of birth or age.")
    elif not (13 <= age <= 100):
        errors.append("Age must be between 13 and 100.")
    sex = form.get("sex")
    if sex not in ("male", "female", "other"):
        errors.append("Select biological sex (used for energy estimation).")
    height_cm = _f(form.get("height_cm"))
    ft, inch = _f(form.get("height_ft")), _f(form.get("height_in"))
    if height_cm is None and ft is not None:
        height_cm = ft * 30.48 + (inch or 0) * 2.54
    if height_cm is None or not (100 <= height_cm <= 230):
        errors.append("Enter a valid height between 100 and 230 cm.")
    weight = _f(form.get("weight_kg"))
    if weight is None or not (25 <= weight <= 350):
        errors.append("Enter a valid current weight between 25 and 350 kg.")
    target = _f(form.get("target_weight_kg"))
    if target is not None and not (25 <= target <= 350):
        errors.append("Target weight must be between 25 and 350 kg.")
    goal = form.get("goal")
    if goal not in nutrition.GOALS:
        errors.append("Choose a primary goal.")
    activity = form.get("activity_level")
    if activity not in nutrition.ACTIVITY_LEVELS:
        errors.append("Choose an activity level.")
    diet = form.get("diet_preference")
    if diet not in nutrition.DIETS:
        errors.append("Choose a dietary preference.")
    if goal in ("lose", "gain") and target is None:
        errors.append("Enter a target weight for your weight goal.")
    rate = _f(form.get("rate_kg_per_week"))
    if goal == "lose":
        rate = 0.75 if rate is None else rate
        if not (0.1 <= rate <= 1.5):
            errors.append("Weekly weight-loss rate should be between 0.1 and 1.5 kg/week.")
    elif goal in ("gain", "muscle", "recomp"):
        rate = 0.25 if rate is None else rate
        if not (0.05 <= rate <= 1.0):
            errors.append("Weekly rate should be between 0.05 and 1.0 kg/week.")
    else:
        rate = 0.0
    flags = {
        "pregnancy": bool(form.get("flag_pregnancy")),
        "breastfeeding": bool(form.get("flag_breastfeeding")),
        "eating_disorder": bool(form.get("flag_eating_disorder")),
        "medical_condition": bool(form.get("flag_medical_condition")),
    }
    data = {
        "dob": dob, "age": age, "sex": sex, "height_cm": round(height_cm, 1) if height_cm else None,
        "weight_kg": round(weight, 1) if weight else None, "target_weight_kg": round(target, 1) if target else (round(weight, 1) if weight else None),
        "activity_level": activity, "exercise_frequency": (form.get("exercise_frequency") or "").strip() or None,
        "exercise_type": (form.get("exercise_type") or "").strip()[:120] or None,
        "daily_steps": int(_f(form.get("daily_steps"))) if _f(form.get("daily_steps")) else None,
        "diet_preference": diet, "allergies": (form.get("allergies") or "").strip()[:250] or None,
        "cuisine_preferences": ", ".join(form.getlist("cuisine_preferences"))[:200] or None,
        "meals_per_day": int(_f(form.get("meals_per_day"))) if _f(form.get("meals_per_day")) else 3,
        "wake_time": (form.get("wake_time") or "").strip() or None,
        "sleep_time": (form.get("sleep_time") or "").strip() or None,
        "goal": goal, "rate_kg_per_week": round(rate, 2), "medical_flags": flags,
        "katori_ml": _f(form.get("katori_ml")) or 150, "bowl_ml": _f(form.get("bowl_ml")) or 180,
        "glass_ml": _f(form.get("glass_ml")) or 240,
    }
    return data, errors


@bp.route("/onboarding", methods=["GET", "POST"])
@login_required
def onboarding():
    user_id = g.user["id"]
    profile = g.profile or {}
    edit_mode = bool(profile.get("onboarded"))
    if request.method == "POST":
        data, errors = _parse_form(request.form)
        if errors:
            return render_template("onboarding.html", profile={**profile, **data}, errors=errors,
                                   edit_mode=edit_mode, preview=None), 400
        old_weight = profile.get("weight_kg")
        cols = ["dob", "age", "sex", "height_cm", "weight_kg", "target_weight_kg", "activity_level",
                "exercise_frequency", "exercise_type", "daily_steps", "diet_preference", "allergies",
                "cuisine_preferences", "meals_per_day", "wake_time", "sleep_time", "goal",
                "rate_kg_per_week", "medical_flags", "katori_ml", "bowl_ml", "glass_ml", "onboarded", "updated_at"]
        vals = []
        for c in cols:
            if c == "medical_flags":
                vals.append(json.dumps(data["medical_flags"]))
            elif c == "onboarded":
                vals.append(1)
            elif c == "updated_at":
                vals.append(date.today().isoformat())
            else:
                vals.append(data.get(c))
        placeholders = ",".join(["?"] * len(cols))
        updates = ",".join([f"{c}=excluded.{c}" for c in cols if c != "user_id"])
        execute(f"INSERT INTO profiles (user_id,{','.join(cols)}) VALUES (?,{placeholders}) "
                f"ON CONFLICT(user_id) DO UPDATE SET {updates}", [user_id] + vals)
        new_name = (request.form.get("name") or "").strip()[:80]
        if new_name:
            execute("UPDATE users SET name=? WHERE id=?", (new_name, user_id))
        if not profile.get("onboarded"):
            # also store a weight baseline
            if not query_one("SELECT id FROM weight_logs WHERE user_id=?", (user_id,)):
                execute("INSERT INTO weight_logs (user_id, log_date, weight_kg) VALUES (?,?,?)",
                        (user_id, date.today().isoformat(), data["weight_kg"]))
            flash("Profile saved. Here are your personalised targets.", "success")
        else:
            if old_weight is None or abs(float(old_weight) - float(data["weight_kg"])) >= 0.05:
                tracking.add_weight(user_id, date.today().isoformat(), data["weight_kg"], notes="Updated in profile")
            flash("Profile updated. Targets have been recalculated.", "success")
        return redirect(url_for("dashboard.home"))

    preview = None
    if edit_mode:
        latest = tracking.latest_trend_weight(user_id)
        preview = nutrition.calculate_targets(profile, weight_kg=latest)
    return render_template("onboarding.html", profile=profile, errors=[], edit_mode=edit_mode, preview=preview)
