"""Exercise logging and approximate calorie-burn estimates."""
from __future__ import annotations

import math
from datetime import date, timedelta

from src.db import execute, query, query_one, query_batch

STRENGTH_METS = {"light": 2.5, "moderate": 3.5, "vigorous": 6.0}


def _number(value, label: str, *, optional: bool = False) -> float | None:
    if value is None or str(value).strip() == "":
        if optional:
            return None
        raise ValueError(f"Enter {label}.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Enter a valid {label}.") from None
    if not math.isfinite(number):
        raise ValueError(f"Enter a valid {label}.")
    return number


def _integer(value, label: str, minimum: int, maximum: int) -> int:
    number = _number(value, label)
    if not number.is_integer() or not minimum <= number <= maximum:
        raise ValueError(f"{label.capitalize()} must be a whole number from {minimum} to {maximum}.")
    return int(number)


def _strength_duration_min(sets: int, reps: int) -> float:
    estimated = (sets * reps * 3 + max(sets - 1, 0) * 90) / 60
    duration = round(max(1, estimated), 1)
    if duration > 360:
        raise ValueError("Sets and reps cannot estimate more than 6 hours of strength training.")
    return duration


def estimate_kcal(activity_type: str, weight_kg: float, duration_min: float, *,
                  speed_kmh: float | None = None, incline_pct: float | None = None,
                  intensity: str = "moderate") -> float:
    """Estimate gross energy expenditure from body mass, duration and activity."""
    weight = _number(weight_kg, "body weight")
    duration = _number(duration_min, "duration")
    if not 25 <= weight <= 350:
        raise ValueError("Body weight must be between 25 and 350 kg.")
    if not 1 <= duration <= 360:
        raise ValueError("Duration must be between 1 and 360 minutes.")

    if activity_type == "walking":
        speed = _number(speed_kmh, "walking speed")
        incline = _number(incline_pct, "incline")
        if not 1 <= speed <= 8:
            raise ValueError("Walking speed must be between 1 and 8 km/h.")
        if not 0 <= incline <= 15:
            raise ValueError("Incline must be between 0 and 15%.")
        speed_m_min = speed * 1000 / 60
        vo2_ml_kg_min = 0.1 * speed_m_min + 1.8 * speed_m_min * (incline / 100) + 3.5
        kcal = vo2_ml_kg_min * weight / 1000 * 5 * duration
    elif activity_type == "strength":
        if intensity not in STRENGTH_METS:
            raise ValueError("Choose a valid strength-training effort.")
        kcal = STRENGTH_METS[intensity] * weight * duration / 60
    else:
        raise ValueError("Choose walking or strength training.")
    return round(kcal, 1)


def add_entry(user_id: int, body_weight_kg: float, form) -> int:
    activity_type = (form.get("activity_type") or "").strip()
    name = (form.get("name") or "").strip()[:80]
    log_date = (form.get("log_date") or date.today().isoformat()).strip()
    try:
        parsed_date = date.fromisoformat(log_date)
    except ValueError:
        raise ValueError("Enter a valid workout date.") from None
    if parsed_date > date.today():
        raise ValueError("Cannot log exercise for a future date.")

    if activity_type == "walking":
        duration = _number(form.get("duration_min"), "duration")
        name = name or "Treadmill walk"
        speed = _number(form.get("speed_kmh"), "average speed")
        incline = _number(form.get("incline_pct"), "incline")
        sets = reps = None
        load = intensity = None
    elif activity_type == "strength":
        if not name:
            raise ValueError("Enter the exercise name.")
        sets = _integer(form.get("sets"), "sets", 1, 100)
        reps = _integer(form.get("reps"), "reps per set", 1, 500)
        duration = _strength_duration_min(sets, reps)
        load = _number(form.get("load_kg"), "weight", optional=True)
        if load is not None and not 0 <= load <= 500:
            raise ValueError("Weight must be between 0 and 500 kg.")
        intensity = (form.get("intensity") or "moderate").strip()
        speed = incline = None
    else:
        raise ValueError("Choose walking or strength training.")

    kcal = estimate_kcal(
        activity_type, body_weight_kg, duration, speed_kmh=speed,
        incline_pct=incline, intensity=intensity or "moderate",
    )
    return execute(
        """INSERT INTO exercise_entries
           (user_id, log_date, activity_type, name, duration_min, sets, reps, load_kg,
            speed_kmh, incline_pct, intensity, kcal)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (user_id, log_date, activity_type, name, duration, sets, reps, load,
         speed, incline, intensity, kcal),
    )


def day_summary(user_id: int, log_date: str) -> dict:
    rows = query(
        """SELECT id, log_date, activity_type, name, duration_min, sets, reps, load_kg,
                  speed_kmh, incline_pct, intensity, kcal
           FROM exercise_entries WHERE user_id=? AND log_date=? ORDER BY id DESC""",
        (user_id, log_date),
    )
    entries = [dict(row) for row in rows]
    return {"entries": entries, "total_kcal": round(sum(float(e["kcal"] or 0) for e in entries))}


def history(user_id: int, days: int = 30) -> list[dict]:
    start_date = (date.today() - timedelta(days=days - 1)).isoformat()
    rows = query(
        """SELECT id, log_date, activity_type, name, duration_min, sets, reps, load_kg,
                  speed_kmh, incline_pct, intensity, kcal
           FROM exercise_entries WHERE user_id=? AND log_date>=?
           ORDER BY log_date DESC, id DESC""",
        (user_id, start_date),
    )
    grouped = {}
    for row in rows:
        entry = dict(row)
        day = grouped.setdefault(entry["log_date"], {"log_date": entry["log_date"], "entries": [], "total_kcal": 0.0})
        day["entries"].append(entry)
        day["total_kcal"] += float(entry["kcal"] or 0)
    for day in grouped.values():
        day["total_kcal"] = round(day["total_kcal"])
    return list(grouped.values())


def page_data(user_id: int, selected_date: str, days: int = 30) -> dict:
    start_date = (date.today() - timedelta(days=days - 1)).isoformat()
    weight_rows, exercise_rows = query_batch([
        ("SELECT log_date, weight_kg FROM weight_logs WHERE user_id=? ORDER BY log_date", (user_id,)),
        ("""SELECT id, log_date, activity_type, name, duration_min, sets, reps, load_kg,
                   speed_kmh, incline_pct, intensity, kcal
            FROM exercise_entries
            WHERE user_id=? AND (log_date>=? OR log_date=?)
            ORDER BY log_date DESC, id DESC""",
         (user_id, start_date, selected_date)),
    ])
    weights = [row for row in weight_rows if row["weight_kg"] is not None]
    recent_weights = weights[-7:]
    trend_weight = (round(sum(float(row["weight_kg"]) for row in recent_weights) / len(recent_weights), 2)
                    if recent_weights else None)
    entries = [dict(row) for row in exercise_rows]
    selected_entries = [entry for entry in entries if entry["log_date"] == selected_date]
    grouped = {}
    for entry in entries:
        day = grouped.setdefault(entry["log_date"], {
            "log_date": entry["log_date"], "entries": [], "total_kcal": 0.0,
        })
        day["entries"].append(entry)
        day["total_kcal"] += float(entry["kcal"] or 0)
    for day in grouped.values():
        day["total_kcal"] = round(day["total_kcal"])
    return {
        "trend_weight": trend_weight,
        "summary": {
            "entries": selected_entries,
            "total_kcal": round(sum(float(entry["kcal"] or 0) for entry in selected_entries)),
        },
        "history": list(grouped.values()),
    }


def totals_by_day(user_id: int, start_date: str, end_date: str) -> dict[str, int]:
    rows = query(
        """SELECT log_date, SUM(kcal) AS kcal FROM exercise_entries
           WHERE user_id=? AND log_date>=? AND log_date<=? GROUP BY log_date""",
        (user_id, start_date, end_date),
    )
    return {row["log_date"]: round(float(row["kcal"] or 0)) for row in rows}


def delete_entry(user_id: int, entry_id: int) -> bool:
    if not query_one("SELECT id FROM exercise_entries WHERE id=? AND user_id=?", (entry_id, user_id)):
        return False
    execute("DELETE FROM exercise_entries WHERE id=? AND user_id=?", (entry_id, user_id))
    return True
