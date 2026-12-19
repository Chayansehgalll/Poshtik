"""Meals, water, weight tracking, reports and suggestions (deterministic)."""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from src.db import execute, query, query_one, query_batch
from src.services.nutrition import (
    NUTRIENTS, aggregate_nutrients, calculate_targets, scale_nutrients, status_for,
)
from src.services import foods as food_svc

MEAL_TYPES = [("breakfast", "Breakfast"), ("lunch", "Lunch"), ("snacks", "Evening snacks"),
              ("dinner", "Dinner"), ("other", "Other")]
MEAL_LABELS = dict(MEAL_TYPES)


def today() -> str:
    return date.today().isoformat()


def _iso(d: date) -> str:
    return d.isoformat()


def parse_date(s: str | None, default: str | None = None) -> str:
    if s:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").date().isoformat()
        except ValueError:
            pass
    return default or today()


# ---------------------------------------------------------------- meal entries
def _row_entry(row) -> dict:
    d = dict(row)
    try:
        d["nutrients"] = json.loads(d.get("nutrients") or "{}")
    except Exception:
        d["nutrients"] = {}
    return d


def add_entry(user_id: int, *, name: str, meal_type: str, log_date: str | None = None,
              food_id: int | None = None, grams: float | None = None, quantity: float | None = None,
              unit: str | None = None, nutrients: dict | None = None, source: str = "manual",
              confidence: str = "estimated", ai_group: str | None = None, notes: str | None = None) -> int:
    name = (name or "").strip()[:120]
    if not name:
        raise ValueError("Food name is required")
    if meal_type not in MEAL_LABELS:
        meal_type = "other"
    log_date = parse_date(log_date)
    if log_date > today():
        raise ValueError("Cannot log food for a future date")
    if grams is not None and (float(grams) <= 0 or float(grams) > 5000):
        raise ValueError("Portion grams must be between 0 and 5000")
    if food_id:
        food = food_svc.get_food(food_id)
        if not food:
            raise ValueError("Food not found in database")
        grams = float(grams or food["serving_grams"] or 100)
        nutrients = scale_nutrients(food["nutrients"], grams)
        name = (name or "").strip() or food["name"]
        confidence = "reference"
    if not nutrients:
        raise ValueError("Nutrition values are required")
    n = {k: (round(float(v), 3) if v is not None else None) for k, v in nutrients.items() if k in NUTRIENTS}
    return execute(
        """INSERT INTO meal_entries (user_id, log_date, meal_type, name, food_id, quantity, unit, grams,
           kcal, protein_g, carbs_g, fat_g, fiber_g, nutrients, source, confidence, ai_group, notes)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (user_id, log_date, meal_type, name, food_id, quantity, unit, grams,
         n.get("kcal") or 0, n.get("protein_g") or 0, n.get("carbs_g") or 0, n.get("fat_g") or 0,
         n.get("fiber_g") or 0, json.dumps(n, ensure_ascii=False), source, confidence, ai_group,
         (notes or "")[:400]),
    )


def get_entry(user_id: int, entry_id: int) -> dict | None:
    row = query_one("SELECT * FROM meal_entries WHERE id=? AND user_id=?", (entry_id, user_id))
    return _row_entry(row) if row else None


def update_entry(user_id: int, entry_id: int, payload: dict) -> dict:
    entry = get_entry(user_id, entry_id)
    if not entry:
        raise ValueError("Entry not found")
    name = str(payload.get("name", entry["name"])).strip()[:120] or entry["name"]
    meal_type = payload.get("meal_type", entry["meal_type"])
    if meal_type not in MEAL_LABELS:
        meal_type = entry["meal_type"]
    log_date = parse_date(payload.get("log_date"), entry["log_date"])
    notes = payload.get("notes", entry["notes"])
    nutrients = None
    if payload.get("nutrients"):
        nutrients = {k: (round(float(v), 3) if v is not None else None)
                     for k, v in payload["nutrients"].items() if k in NUTRIENTS}
        grams = entry["grams"]
        if payload.get("grams") is not None:
            grams = float(payload["grams"])
    elif payload.get("grams") is not None:
        grams = float(payload["grams"])
        if grams <= 0 or grams > 5000:
            raise ValueError("Portion grams must be between 0 and 5000")
        if entry.get("food_id"):
            food = food_svc.get_food(entry["food_id"])
            per100 = food["nutrients"] if food else {}
            nutrients = scale_nutrients(per100, grams) if per100 else _rescale(entry["nutrients"], entry["grams"], grams)
        else:
            nutrients = _rescale(entry["nutrients"], entry["grams"], grams)
    else:
        grams = entry["grams"]
    n = nutrients or entry["nutrients"]
    execute(
        """UPDATE meal_entries SET name=?, meal_type=?, log_date=?, grams=?, kcal=?, protein_g=?,
           carbs_g=?, fat_g=?, fiber_g=?, nutrients=?, notes=? WHERE id=? AND user_id=?""",
        (name, meal_type, log_date, grams, n.get("kcal") or 0, n.get("protein_g") or 0,
         n.get("carbs_g") or 0, n.get("fat_g") or 0, n.get("fiber_g") or 0,
         json.dumps(n, ensure_ascii=False), notes, entry_id, user_id),
    )
    return get_entry(user_id, entry_id)


def _rescale(nutrients: dict, old_grams: float, new_grams: float) -> dict:
    old = float(old_grams or 0)
    if old <= 0:
        return nutrients
    factor = float(new_grams) / old
    return {k: (round(float(v) * factor, 3) if v is not None else None) for k, v in nutrients.items()}


def delete_entry(user_id: int, entry_id: int) -> bool:
    db_row = get_entry(user_id, entry_id)
    if not db_row:
        return False
    execute("DELETE FROM meal_entries WHERE id=? AND user_id=?", (entry_id, user_id))
    return True


def get_entries(user_id: int, log_date: str) -> list[dict]:
    rows = query("SELECT * FROM meal_entries WHERE user_id=? AND log_date=? ORDER BY id", (user_id, log_date))
    return [_row_entry(r) for r in rows]


def group_by_meal(entries: list[dict]) -> list[dict]:
    groups = {k: {"key": k, "label": label, "entries": [], "totals": None} for k, label in MEAL_TYPES}
    for e in entries:
        key = e["meal_type"] if e["meal_type"] in groups else "other"
        groups[key]["entries"].append(e)
    out = []
    for k, _ in MEAL_TYPES:
        g = groups[k]
        agg = aggregate_nutrients(g["entries"])
        g["totals"] = agg["totals"]
        if g["entries"] or k != "other":
            out.append(g)
    return out


# ---------------------------------------------------------------- water
def add_water(user_id: int, ml: float, log_date: str | None = None) -> None:
    ml = float(ml)
    if ml <= 0 or ml > 5000:
        raise ValueError("Water amount must be between 0 and 5000 ml")
    execute("INSERT INTO water_logs (user_id, log_date, ml) VALUES (?,?,?)",
            (user_id, parse_date(log_date), ml))


def water_total(user_id: int, log_date: str) -> float:
    row = query_one("SELECT COALESCE(SUM(ml),0) AS total FROM water_logs WHERE user_id=? AND log_date=?",
                    (user_id, log_date))
    return float(row["total"] or 0)


def water_history(user_id: int, days: int = 14) -> list[dict]:
    start = (date.today() - timedelta(days=days - 1)).isoformat()
    rows = query("""SELECT log_date, SUM(ml) AS ml FROM water_logs WHERE user_id=? AND log_date>=?
                    GROUP BY log_date ORDER BY log_date""", (user_id, start))
    return [{"date": r["log_date"], "ml": round(r["ml"], 0)} for r in rows]


# ---------------------------------------------------------------- weights
def cm_to_inches(value: float) -> float:
    return round(float(value) / 2.54, 1)


def inches_to_cm(value: float) -> float:
    return round(float(value) * 2.54, 1)


def _trend(points: list[tuple[str, float]], window_days: int = 7):
    """Return rolling average of readings within the trailing window for each point."""
    out = []
    for i, (d, w) in enumerate(points):
        dt = datetime.strptime(d, "%Y-%m-%d").date()
        vals = [ww for dd, ww in points[:i + 1]
                if (dt - datetime.strptime(dd, "%Y-%m-%d").date()).days < window_days and ww is not None]
        out.append(round(sum(vals) / len(vals), 3) if vals else None)
    return out


def _validated_weight_values(log_date: str | None, weight_kg: float | None,
                             waist_cm: float | None, body_fat_pct: float | None):
    d = parse_date(log_date)
    if d > today():
        raise ValueError("Cannot log weight for a future date")
    if weight_kg is not None:
        weight_kg = float(weight_kg)
        if not (20 <= weight_kg <= 400):
            raise ValueError("Weight must be between 20 and 400 kg")
    if waist_cm is not None:
        waist_cm = float(waist_cm)
        if not (30 <= waist_cm <= 250):
            raise ValueError("Waist must be between 30 and 250 cm (11.8–98.4 in)")
    if body_fat_pct is not None:
        body_fat_pct = float(body_fat_pct)
        if not (2 <= body_fat_pct <= 75):
            raise ValueError("Body fat % must be between 2 and 75")
    if weight_kg is None and waist_cm is None and body_fat_pct is None:
        raise ValueError("Enter at least one measurement")
    return d, weight_kg, waist_cm, body_fat_pct


def add_weight(user_id: int, log_date: str | None, weight_kg: float | None = None,
               waist_cm: float | None = None, body_fat_pct: float | None = None,
               notes: str | None = None) -> None:
    d, weight_kg, waist_cm, body_fat_pct = _validated_weight_values(
        log_date, weight_kg, waist_cm, body_fat_pct,
    )
    execute(
        """INSERT INTO weight_logs (user_id, log_date, weight_kg, waist_cm, body_fat_pct, notes)
           VALUES (?,?,?,?,?,?)
           ON CONFLICT(user_id, log_date) DO UPDATE SET
             weight_kg=COALESCE(excluded.weight_kg, weight_logs.weight_kg),
             waist_cm=COALESCE(excluded.waist_cm, weight_logs.waist_cm),
             body_fat_pct=COALESCE(excluded.body_fat_pct, weight_logs.body_fat_pct),
             notes=COALESCE(excluded.notes, weight_logs.notes)""",
        (user_id, d, weight_kg, waist_cm, body_fat_pct, notes),
    )


def update_weight(user_id: int, log_date: str | None, weight_kg: float | None = None,
                  waist_cm: float | None = None, body_fat_pct: float | None = None,
                  notes: str | None = None) -> None:
    d, weight_kg, waist_cm, body_fat_pct = _validated_weight_values(
        log_date, weight_kg, waist_cm, body_fat_pct,
    )
    if not query_one("SELECT id FROM weight_logs WHERE user_id=? AND log_date=?", (user_id, d)):
        raise ValueError("No measurement exists for that date to edit.")
    execute(
        """UPDATE weight_logs SET weight_kg=?, waist_cm=?, body_fat_pct=?, notes=?
           WHERE user_id=? AND log_date=?""",
        (weight_kg, waist_cm, body_fat_pct, (notes or "")[:200] or None, user_id, d),
    )


def weight_logs(user_id: int) -> list[dict]:
    rows = query("SELECT * FROM weight_logs WHERE user_id=? ORDER BY log_date", (user_id,))
    return [dict(r) for r in rows]


def weight_overview(user_id: int, profile: dict, targets: dict | None = None,
                    logs: list[dict] | None = None) -> dict:
    logs = logs if logs is not None else weight_logs(user_id)
    pts = [(l["log_date"], l["weight_kg"]) for l in logs if l["weight_kg"] is not None]
    if not pts:
        return {"points": [], "has_data": False, "start": profile.get("weight_kg"),
                "current": None, "target": profile.get("target_weight_kg")}
    dates = [p[0] for p in pts]
    vals = [p[1] for p in pts]
    trend = _trend(pts)
    start = profile.get("weight_kg") or vals[0]
    target = float(profile.get("target_weight_kg") or vals[-1])
    goal = profile.get("goal") or "maintain"
    current = vals[-1]
    current_trend = trend[-1] if trend else current

    def trend_near(days_ago: int):
        cutoff = (date.today() - timedelta(days=days_ago)).isoformat()
        idx = None
        for i in range(len(dates) - 1, -1, -1):
            if dates[i] <= cutoff:
                idx = i
                break
        return trend[idx] if idx is not None else None

    t7 = trend_near(7)
    t28 = trend_near(28)
    weekly_change = round(current_trend - t7, 2) if t7 is not None else None
    monthly_change = round(current_trend - t28, 2) if t28 is not None else None
    total_change = round(current_trend - float(start), 2)
    total_to_go = abs(target - float(start))
    if goal in ("lose", "recomp") and target < start:
        progress = (float(start) - current_trend) / total_to_go * 100 if total_to_go > 0 else 0
    elif goal in ("gain", "muscle") and target > start:
        progress = (current_trend - float(start)) / total_to_go * 100 if total_to_go > 0 else 0
    else:
        progress = None
    progress = max(0.0, min(100.0, progress)) if progress is not None else None

    eta = None
    rate = (weekly_change if weekly_change is not None else None)
    if rate and ((target < current_trend and rate < -0.05) or (target > current_trend and rate > 0.05)):
        weeks = abs(target - current_trend) / abs(rate)
        if 0 < weeks < 520:
            eta = {"weeks": round(weeks, 1), "date": _iso(date.today() + timedelta(weeks=weeks))}

    latest = logs[-1]
    return {
        "has_data": True, "points": [{"date": d, "weight": w, "trend": tr} for d, w, tr in zip(dates, vals, trend)],
        "start": float(start), "current": round(current, 1), "trend": round(current_trend, 2),
        "target": target, "goal": goal,
        "total_change": total_change, "total_lost": round(max(0.0, float(start) - current_trend), 2),
        "total_gained": round(max(0.0, current_trend - float(start)), 2),
        "weekly_change": weekly_change, "monthly_change": monthly_change,
        "progress_pct": round(progress, 1) if progress is not None else None,
        "eta": eta, "latest": latest,
        "waist_cm": latest.get("waist_cm"), "body_fat_pct": latest.get("body_fat_pct"),
        "note": "Daily weight moves with water, salt and glycogen. Judge progress from the 7-day trend over weeks, not a single weigh-in.",
    }


def latest_trend_weight(user_id: int, logs: list[dict] | None = None) -> float | None:
    source = logs if logs is not None else weight_logs(user_id)
    pts = [(l["log_date"], l["weight_kg"]) for l in source if l["weight_kg"] is not None]
    if not pts:
        return None
    recent = pts[-7:]
    return round(sum(p[1] for p in recent) / len(recent), 2)


# ---------------------------------------------------------------- daily summary
def daily_summary(user_id: int, log_date: str, profile: dict, targets: dict, *,
                  entries: list[dict] | None = None, water_ml: float | None = None,
                  exercise_entries: list[dict] | None = None) -> dict:
    entries = get_entries(user_id, log_date) if entries is None else entries
    agg = aggregate_nutrients(entries)
    t = targets["targets"]
    macros = []
    for key in ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g"):
        info = {"target": t.get(key), "kind": "target", "unit": NUTRIENTS[key][1], "label": NUTRIENTS[key][0]}
        st = status_for(key, agg["totals"][key], info)
        st["key"] = key
        st["label"] = NUTRIENTS[key][0]
        st["unit"] = NUTRIENTS[key][1]
        st["known"] = agg["known"][key]
        macros.append(st)
    micro_groups = {"vitamin": [], "mineral": [], "limit": [], "other": []}
    for key, info in (targets.get("micros") or {}).items():
        st = status_for(key, agg["totals"][key], info)
        st.update({"key": key, "label": info["label"], "unit": info["unit"], "kind": info["kind"],
                   "known": agg["known"][key], "group": NUTRIENTS[key][2]})
        grp = NUTRIENTS[key][2]
        micro_groups[grp if grp in micro_groups else "other"].append(st)
    for key, info in (targets.get("limits") or {}).items():
        st = status_for(key, agg["totals"][key], info)
        st.update({"key": key, "label": info["label"], "unit": info["unit"], "kind": info["kind"],
                   "known": agg["known"][key], "group": "limit"})
        micro_groups["limit"].append(st)
    for key in ("sugar_g", "mono_fat_g", "poly_fat_g"):
        st = status_for(key, agg["totals"][key], {"target": None, "kind": "none"})
        st.update({"key": key, "label": NUTRIENTS[key][0], "unit": NUTRIENTS[key][1],
                   "known": agg["known"][key], "group": "other"})
        micro_groups["other"].append(st)
    kcal_target = t["kcal"]
    consumed = agg["totals"]["kcal"]
    if water_ml is None:
        water_ml = water_total(user_id, log_date)
    if exercise_entries is None:
        from src.services.exercise import day_summary as exercise_day_summary
        exercise_entries = exercise_day_summary(user_id, log_date)["entries"]
    exercise_kcal = round(sum(float(entry["kcal"] or 0) for entry in exercise_entries))
    return {
        "date": log_date, "entries": entries, "meals": group_by_meal(entries),
        "totals": {k: round(v, 2) for k, v in agg["totals"].items()},
        "known": agg["known"], "entry_count": len(entries),
        "calorie_target": kcal_target, "calories_consumed": round(consumed, 0),
        "calories_remaining": round(kcal_target - consumed, 0),
        "calories_over": round(max(consumed - kcal_target, 0), 0),
        "exercise_kcal": exercise_kcal,
        "exercise_entries": exercise_entries,
        "macros": macros, "micro_groups": micro_groups,
        "water_ml": round(water_ml, 0), "water_target_ml": t.get("water_ml"),
        "water_pct": round(water_ml / t["water_ml"] * 100, 0) if t.get("water_ml") else None,
        "targets": targets,
    }


# ---------------------------------------------------------------- weekly report
def weekly_report(user_id: int, end_date: str | None = None) -> dict:
    end = datetime.strptime(parse_date(end_date), "%Y-%m-%d").date()
    start = end - timedelta(days=6)
    days = [(start + timedelta(days=i)).isoformat() for i in range(7)]
    rows = query("SELECT * FROM meal_entries WHERE user_id=? AND log_date>=? AND log_date<=?",
                 (user_id, days[0], days[-1]))
    entries = [_row_entry(r) for r in rows]
    profile = get_profile(user_id) or {}
    trend_w = latest_trend_weight(user_id)
    targets = calculate_targets(profile, weight_kg=trend_w)
    t = targets["targets"]
    by_day = defaultdict(list)
    for e in entries:
        by_day[e["log_date"]].append(e)
    from src.services.exercise import totals_by_day
    exercise_by_day = totals_by_day(user_id, days[0], days[-1])
    logged_days = [d for d in days if by_day.get(d)]
    day_totals = []
    for d in days:
        agg = aggregate_nutrients(by_day.get(d, []))
        day_totals.append({"date": d, "logged": bool(by_day.get(d)),
                           "kcal": round(agg["totals"]["kcal"]), "protein_g": round(agg["totals"]["protein_g"], 1),
                           "carbs_g": round(agg["totals"]["carbs_g"], 1), "fat_g": round(agg["totals"]["fat_g"], 1),
                           "fiber_g": round(agg["totals"]["fiber_g"], 1),
                           "exercise_kcal": exercise_by_day.get(d, 0)})
    n = max(len(logged_days), 1)
    avg = {
        "kcal": round(sum(x["kcal"] for x in day_totals if x["logged"]) / n) if logged_days else 0,
        "protein_g": round(sum(x["protein_g"] for x in day_totals if x["logged"]) / n, 1) if logged_days else 0,
        "carbs_g": round(sum(x["carbs_g"] for x in day_totals if x["logged"]) / n, 1) if logged_days else 0,
        "fat_g": round(sum(x["fat_g"] for x in day_totals if x["logged"]) / n, 1) if logged_days else 0,
        "fiber_g": round(sum(x["fiber_g"] for x in day_totals if x["logged"]) / n, 1) if logged_days else 0,
    }
    # weight trend for the week
    wlogs = [l for l in weight_logs(user_id) if l["weight_kg"] is not None]
    week_w = [l for l in wlogs if days[0] <= l["log_date"] <= days[-1]]
    prev_w = [l for l in wlogs if l["log_date"] < days[0]]
    weight_change = round(week_w[-1]["weight_kg"] - (prev_w[-1]["weight_kg"] if prev_w else week_w[0]["weight_kg"]), 2) if len(week_w) >= 1 and (prev_w or len(week_w) > 1) else None

    gaps = []
    if logged_days:
        if avg["protein_g"] < 0.8 * t["protein_g"]:
            gaps.append({"nutrient": "Protein", "avg": avg["protein_g"], "target": t["protein_g"],
                         "pct": round(avg["protein_g"] / t["protein_g"] * 100)})
        if avg["fiber_g"] < 0.7 * t["fiber_g"]:
            gaps.append({"nutrient": "Fibre", "avg": avg["fiber_g"], "target": t["fiber_g"],
                         "pct": round(avg["fiber_g"] / t["fiber_g"] * 100)})
        week_agg = aggregate_nutrients(entries)
        for key, info in (targets.get("micros") or {}).items():
            if info["kind"] == "RDA" and week_agg["known"].get(key, 0) >= 3:
                avg_micro = week_agg["totals"][key] / n
                if avg_micro < 0.7 * info["target"] and info["target"] > 0:
                    gaps.append({"nutrient": info["label"], "avg": round(avg_micro, 1),
                                 "target": info["target"], "pct": round(avg_micro / info["target"] * 100),
                                 "note": "Based on logged foods that had this data; not a deficiency diagnosis."})

    # consistency score (only meaningful when some data exists)
    score = 0
    if logged_days:
        days_part = len(logged_days) / 7 * 40
        protein_part = min(avg["protein_g"] / t["protein_g"], 1.1) / 1.1 * 25
        fiber_part = min(avg["fiber_g"] / t["fiber_g"], 1.1) / 1.1 * 15
        cal_ratio = avg["kcal"] / t["kcal"] if t["kcal"] else 1
        cal_part = 20 if 0.9 <= cal_ratio <= 1.1 else max(0, 20 - abs(cal_ratio - 1) * 40)
        score = round(days_part + protein_part + fiber_part + cal_part)
    suggestions = []
    if not logged_days:
        suggestions.append("No meals were logged this week. Start by logging just breakfast tomorrow — consistency matters more than perfection.")
    else:
        if len(logged_days) < 5:
            suggestions.append(f"You logged {len(logged_days)} of 7 days. Aim for at least 5 days next week for a more reliable picture.")
        if avg["protein_g"] < 0.8 * t["protein_g"]:
            suggestions.append("Protein was below target on average. Add a protein source to one or two meals: dal + curd, paneer, eggs, sprouts, sattu, soya chunks, or chicken/fish.")
        if avg["fiber_g"] < 0.7 * t["fiber_g"]:
            suggestions.append("Fibre was low. Include a vegetable sabzi, salad, whole dal or a fruit (guava, apple, papaya) daily; try rotis with atta instead of maida where possible.")
        if cal_ratio < 0.85:
            suggestions.append("Average intake was notably below your target — large gaps are hard to sustain. If you are feeling hungry or low on energy, check whether the target or your logging is realistic.")
        elif cal_ratio > 1.15:
            suggestions.append("Average intake was above target. Look at cooking oil/ghee, snacks and sweetened drinks — small reductions there matter more than cutting meals.")
        requested = float(profile.get("rate_kg_per_week") or 0)
        if weight_change is not None and requested and profile.get("goal") in ("lose", "gain"):
            expected = requested if profile.get("goal") == "lose" else -requested
            if profile.get("goal") == "lose":
                if weight_change > -expected * 0.3:
                    suggestions.append("Weight change was slower than planned this week. A single week is noise — check adherence for 2-3 weeks before changing calories.")
                elif weight_change < -expected * 1.8:
                    suggestions.append("Weight dropped faster than planned. Ensure the deficit is not overly aggressive and you are eating enough protein.")
            else:
                if weight_change < expected * 0.3:
                    suggestions.append("Weight gain was slower than planned this week. Give it 2-3 weeks before adjusting the surplus.")
        if len(logged_days) >= 4:
            suggestions.append("Use the 7-day weight trend rather than one weigh-in, and weigh under similar conditions (morning, after toilet, before food).")

    return {
        "start_date": days[0], "end_date": days[-1], "days": day_totals,
        "logged_days": len(logged_days), "avg": avg, "targets": targets,
        "exercise_kcal_total": sum(exercise_by_day.values()),
        "weight_change": weight_change, "weight_trend": trend_w, "gaps": gaps,
        "consistency_score": score, "suggestions": suggestions,
        "disclaimer": "Weekly reports are estimates from your logs. They are educational and are not a diagnosis or medical advice.",
    }


# ---------------------------------------------------------------- profile helpers
def profile_from_row(row) -> dict | None:
    if not row:
        return None
    d = dict(row)
    if d.get("user_id") is None:
        return None
    try:
        d["medical_flags"] = json.loads(d.get("medical_flags") or "{}")
    except (TypeError, ValueError):
        d["medical_flags"] = {}
    return d


def get_profile(user_id: int) -> dict | None:
    return profile_from_row(query_one("SELECT * FROM profiles WHERE user_id=?", (user_id,)))


def user_sizes(profile: dict | None) -> dict:
    p = profile or {}
    return {"katori_ml": p.get("katori_ml") or 150, "medium_bowl_ml": p.get("bowl_ml") or 180,
            "bowl_ml": p.get("bowl_ml") or 180, "glass_ml": p.get("glass_ml") or 240}


def effective_targets(user_id: int, profile: dict | None = None, weight_override: float | None = None) -> dict:
    profile = profile or get_profile(user_id) or {}
    trend_w = weight_override or latest_trend_weight(user_id)
    return calculate_targets(profile, weight_kg=trend_w)


# ---------------------------------------------------------------- history & insights
def recent_entries(user_id: int, limit: int = 12) -> list[dict]:
    rows = query("SELECT * FROM meal_entries WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit))
    return [_row_entry(r) for r in rows]


def frequent_foods_from_entries(entries: list[dict], limit: int = 8) -> list[dict]:
    counts = Counter()
    sample = {}
    for e in entries:
        key = (e["name"], e["food_id"], e["grams"], e["meal_type"])
        counts[key] += 1
        sample.setdefault(key, e)
    out = []
    for key, c in counts.most_common(limit):
        e = dict(sample[key])
        e["count"] = c
        out.append(e)
    return out


def frequent_foods(user_id: int, limit: int = 8, days: int = 30) -> list[dict]:
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = query("SELECT * FROM meal_entries WHERE user_id=? AND log_date>=? ORDER BY id",
                 (user_id, since))
    return frequent_foods_from_entries([_row_entry(r) for r in rows], limit)


def dashboard_data(user_id: int, log_date: str, limit: int = 8) -> dict:
    since = (date.today() - timedelta(days=30)).isoformat()
    results = query_batch([
        ("SELECT * FROM weight_logs WHERE user_id=? ORDER BY log_date", (user_id,)),
        ("SELECT * FROM meal_entries WHERE user_id=? AND log_date=? ORDER BY id", (user_id, log_date)),
        ("SELECT COALESCE(SUM(ml),0) AS total FROM water_logs WHERE user_id=? AND log_date=?",
         (user_id, log_date)),
        ("""SELECT id, log_date, activity_type, name, duration_min, sets, reps, load_kg,
                   speed_kmh, incline_pct, intensity, kcal
            FROM exercise_entries WHERE user_id=? AND log_date=? ORDER BY id DESC""",
         (user_id, log_date)),
        ("SELECT * FROM meal_entries WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)),
        ("SELECT * FROM meal_entries WHERE user_id=? AND log_date>=? ORDER BY id", (user_id, since)),
    ])
    weight_logs, meal_rows, water_rows, exercise_rows, recent_rows, frequent_rows = results
    entries = [_row_entry(row) for row in meal_rows]
    return {
        "weight_logs": [dict(row) for row in weight_logs],
        "entries": entries,
        "water_ml": float(water_rows[0]["total"] or 0),
        "exercise_entries": [dict(row) for row in exercise_rows],
        "recent": [_row_entry(row) for row in recent_rows],
        "frequent": frequent_foods_from_entries([_row_entry(row) for row in frequent_rows], limit),
    }


def insights(user_id: int, days: int = 30) -> dict:
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    rows = query("SELECT * FROM meal_entries WHERE user_id=? AND log_date>=?", (user_id, since))
    entries = [_row_entry(r) for r in rows]
    if not entries:
        return {"has_data": False}
    by_name = defaultdict(lambda: {"count": 0, "kcal": 0.0, "protein": 0.0, "fiber": 0.0})
    for e in entries:
        b = by_name[e["name"]]
        b["count"] += 1
        b["kcal"] += e["kcal"] or 0
        b["protein"] += e["protein_g"] or 0
        b["fiber"] += e["fiber_g"] or 0
    top = sorted(by_name.items(), key=lambda kv: -kv[1]["count"])[:10]
    highest = sorted(entries, key=lambda e: -(e["kcal"] or 0))[:5]
    days_logged = len({e["log_date"] for e in entries})
    agg = aggregate_nutrients(entries)
    per_day = max(days_logged, 1)
    return {
        "has_data": True, "days": days, "days_logged": days_logged,
        "most_consumed": [{"name": k, **v, "kcal": round(v["kcal"]), "protein": round(v["protein"], 1),
                           "fiber": round(v["fiber"], 1)} for k, v in top],
        "highest_calorie": [{"name": e["name"], "log_date": e["log_date"], "kcal": round(e["kcal"] or 0),
                             "grams": e["grams"]} for e in highest],
        "avg_per_logged_day": {k: round(agg["totals"][k] / per_day, 1) for k in ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g")},
        "known": agg["known"],
        "disclaimer": "Based only on foods you logged; missing foods or missing database nutrients can make intakes look lower than they are. Not a deficiency diagnosis.",
    }
