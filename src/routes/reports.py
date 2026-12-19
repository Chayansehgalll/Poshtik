import csv
import io
import json
from datetime import date, timedelta
from flask import Blueprint, render_template, request, Response, g
from src.routes.helpers import onboarded_required
from src.services import tracking
from src.db import query

bp = Blueprint("reports", __name__)


@bp.route("/reports")
@onboarded_required
def reports_page():
    uid = g.user["id"]
    end = tracking.parse_date(request.args.get("end"), tracking.today())
    report = tracking.weekly_report(uid, end)
    ins = tracking.insights(uid, days=30)
    overview = tracking.weight_overview(uid, g.profile, report["targets"])
    prev_end = (date.fromisoformat(end) - timedelta(days=7)).isoformat()
    next_end = (date.fromisoformat(end) + timedelta(days=7)).isoformat()
    if next_end > tracking.today():
        next_end = tracking.today()
    return render_template("reports.html", report=report, insights=ins, overview=overview,
                           end=end, prev_end=prev_end, next_end=next_end, today=tracking.today())


@bp.route("/export/meals.csv")
@onboarded_required
def export_meals():
    rows = query("SELECT * FROM meal_entries WHERE user_id=? ORDER BY log_date, id", (g.user["id"],))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "meal", "food", "grams", "kcal", "protein_g", "carbs_g", "fat_g", "fiber_g",
                "sugar_g", "sodium_mg", "iron_mg", "calcium_mg", "vit_c_mg", "source", "confidence", "notes"])
    for r in rows:
        try:
            n = json.loads(r["nutrients"] or "{}")
        except Exception:
            n = {}
        w.writerow([r["log_date"], r["meal_type"], r["name"], r["grams"], r["kcal"], r["protein_g"],
                    r["carbs_g"], r["fat_g"], r["fiber_g"], n.get("sugar_g"), n.get("sodium_mg"),
                    n.get("iron_mg"), n.get("calcium_mg"), n.get("vit_c_mg"), r["source"], r["confidence"],
                    r["notes"] or ""])
    return _csv_response(buf.getvalue(), f"poshtik-meals-{tracking.today()}.csv")


@bp.route("/export/exercise.csv")
@onboarded_required
def export_exercise():
    rows = query("SELECT * FROM exercise_entries WHERE user_id=? ORDER BY log_date, id", (g.user["id"],))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "activity_type", "exercise", "duration_min", "sets", "reps", "load_kg",
                "speed_kmh", "incline_pct", "intensity", "estimated_kcal"])
    for r in rows:
        w.writerow([r["log_date"], r["activity_type"], r["name"], r["duration_min"], r["sets"],
                    r["reps"], r["load_kg"], r["speed_kmh"], r["incline_pct"], r["intensity"], r["kcal"]])
    return _csv_response(buf.getvalue(), f"poshtik-exercise-{tracking.today()}.csv")


@bp.route("/export/weight.csv")
@onboarded_required
def export_weight():
    rows = query("SELECT * FROM weight_logs WHERE user_id=? ORDER BY log_date", (g.user["id"],))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "weight_kg", "waist_in", "body_fat_pct", "notes"])
    for r in rows:
        waist_in = tracking.cm_to_inches(r["waist_cm"]) if r["waist_cm"] is not None else None
        w.writerow([r["log_date"], r["weight_kg"], waist_in, r["body_fat_pct"], r["notes"] or ""])
    return _csv_response(buf.getvalue(), f"poshtik-weight-{tracking.today()}.csv")


@bp.route("/export/report.csv")
@onboarded_required
def export_report():
    end = tracking.parse_date(request.args.get("end"), tracking.today())
    rep = tracking.weekly_report(g.user["id"], end)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Weekly report", f"{rep['start_date']} to {rep['end_date']}"])
    w.writerow([])
    w.writerow(["date", "logged", "kcal", "exercise_kcal", "protein_g", "carbs_g", "fat_g", "fiber_g"])
    for d in rep["days"]:
        w.writerow([d["date"], "yes" if d["logged"] else "no", d["kcal"], d["exercise_kcal"],
                    d["protein_g"], d["carbs_g"], d["fat_g"], d["fiber_g"]])
    w.writerow(["estimated_exercise_kcal_total", rep["exercise_kcal_total"]])
    w.writerow([])
    w.writerow(["average (logged days)", rep["avg"]["kcal"], rep["avg"]["protein_g"], rep["avg"]["carbs_g"],
                rep["avg"]["fat_g"], rep["avg"]["fiber_g"]])
    w.writerow(["target", rep["targets"]["calorie_target"], rep["targets"]["targets"]["protein_g"],
                rep["targets"]["targets"]["carbs_g"], rep["targets"]["targets"]["fat_g"], rep["targets"]["targets"]["fiber_g"]])
    w.writerow(["logged_days", rep["logged_days"], "consistency_score", rep["consistency_score"]])
    w.writerow(["weight_change_kg", rep["weight_change"], "weight_trend_kg", rep["weight_trend"]])
    w.writerow([])
    w.writerow(["nutritional gaps (from logged foods)"])
    for gap in rep["gaps"]:
        w.writerow([gap["nutrient"], gap["avg"], gap["target"], f"{gap['pct']}%"])
    w.writerow([])
    w.writerow(["suggestions"])
    for s in rep["suggestions"]:
        w.writerow([s])
    w.writerow([])
    w.writerow([rep["disclaimer"]])
    return _csv_response(buf.getvalue(), f"poshtik-weekly-report-{rep['start_date']}.csv")


@bp.route("/export/data.json")
@onboarded_required
def export_data():
    uid = g.user["id"]
    data = {
        "exported_at": tracking.today(),
        "profile": {k: v for k, v in (g.profile or {}).items() if k != "user_id"},
        "meals": [dict(r) for r in query("SELECT log_date, meal_type, name, grams, kcal, protein_g, carbs_g, fat_g, fiber_g, nutrients, source, confidence, notes FROM meal_entries WHERE user_id=?", (uid,))],
        "exercise": [dict(r) for r in query("SELECT log_date, activity_type, name, duration_min, sets, reps, load_kg, speed_kmh, incline_pct, intensity, kcal FROM exercise_entries WHERE user_id=? ORDER BY log_date, id", (uid,))],
        "water": [dict(r) for r in query("SELECT log_date, ml FROM water_logs WHERE user_id=?", (uid,))],
        "weights": [dict(r) for r in query("SELECT log_date, weight_kg, waist_cm, body_fat_pct, notes FROM weight_logs WHERE user_id=?", (uid,))],
    }
    for measurement in data["weights"]:
        waist_cm = measurement["waist_cm"]
        measurement["waist_in"] = tracking.cm_to_inches(waist_cm) if waist_cm is not None else None
    for m in data["meals"]:
        try:
            m["nutrients"] = json.loads(m["nutrients"] or "{}")
        except Exception:
            m["nutrients"] = {}
    return Response(json.dumps(data, ensure_ascii=False, indent=2), mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename=poshtik-data-{tracking.today()}.json"})


def _csv_response(text: str, filename: str) -> Response:
    return Response("\ufeff" + text, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})
