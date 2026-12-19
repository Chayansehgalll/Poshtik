from datetime import date, timedelta
from flask import Blueprint, render_template, request, jsonify, g
from src.routes.helpers import onboarded_required
from src.services import tracking, foods as food_svc
from src.db import query_one

bp = Blueprint("dashboard", __name__)


@bp.route("/dashboard")
@onboarded_required
def home():
    uid = g.user["id"]
    d = tracking.parse_date(request.args.get("date"), tracking.today())
    if d > tracking.today():
        d = tracking.today()
    profile = g.profile
    data = tracking.dashboard_data(uid, d)
    weight_logs = data["weight_logs"]
    trend_weight = tracking.latest_trend_weight(uid, weight_logs)
    targets = tracking.effective_targets(uid, profile, trend_weight or profile.get("weight_kg"))
    summary = tracking.daily_summary(
        uid, d, profile, targets, entries=data["entries"], water_ml=data["water_ml"],
        exercise_entries=data["exercise_entries"],
    )
    overview = tracking.weight_overview(uid, profile, targets, logs=weight_logs)
    recent = data["recent"]
    frequent = data["frequent"]
    prev_d = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
    next_d = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    return render_template("dashboard.html", summary=summary, targets=targets, overview=overview,
                           recent=recent, frequent=frequent, d=d, prev_d=prev_d,
                           next_d=next_d, is_today=d == tracking.today(),
                           meal_types=tracking.MEAL_TYPES, today=tracking.today())


@bp.route("/api/summary")
@onboarded_required
def api_summary():
    uid = g.user["id"]
    d = tracking.parse_date(request.args.get("date"), tracking.today())
    targets = tracking.effective_targets(uid, g.profile)
    s = tracking.daily_summary(uid, d, g.profile, targets)
    return jsonify({"ok": True, "date": d, "calories_consumed": s["calories_consumed"],
                    "calorie_target": s["calorie_target"], "calories_remaining": s["calories_remaining"],
                    "exercise_kcal": s["exercise_kcal"],
                    "exercise_count": len(s["exercise_entries"]),
                    "water_ml": s["water_ml"], "entry_count": s["entry_count"]})


@bp.route("/api/foods/search")
@onboarded_required
def api_food_search():
    q = request.args.get("q", "")
    cat = request.args.get("category") or None
    return jsonify({"items": food_svc.search_foods(q, cat, limit=30)})


@bp.route("/api/foods/<int:fid>")
@onboarded_required
def api_food(fid):
    f = food_svc.get_food(fid)
    if not f:
        return jsonify({"ok": False, "error": "Food not found"}), 404
    return jsonify({"ok": True, "food": food_svc.public_food(f)})


@bp.route("/api/quick-items")
@onboarded_required
def api_quick_items():
    uid = g.user["id"]
    freq = tracking.frequent_foods(uid, 8)
    recent = tracking.recent_entries(uid, 12)
    def slim(e):
        return {"id": e["id"], "name": e["name"], "food_id": e.get("food_id"), "grams": e.get("grams"),
                "meal_type": e.get("meal_type"), "kcal": round(e.get("kcal") or 0),
                "nutrients": e.get("nutrients") or {}, "count": e.get("count")}
    return jsonify({"frequent": [slim(e) for e in freq], "recent": [slim(e) for e in recent]})
