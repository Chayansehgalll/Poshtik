from flask import Blueprint, render_template, request, jsonify, g
from src.routes.helpers import onboarded_required
from src.services import tracking, nutrition

bp = Blueprint("planner", __name__)


def _diet_for(profile: dict, override: str | None = None) -> str:
    if override in ("vegetarian", "eggetarian", "nonveg", "vegan"):
        return override
    d = (profile or {}).get("diet_preference") or "vegetarian"
    return d if d in ("vegetarian", "eggetarian", "nonveg", "vegan") else "vegetarian"


@bp.route("/planner")
@onboarded_required
def planner_page():
    profile = g.profile
    targets = tracking.effective_targets(g.user["id"], profile)
    diet = _diet_for(profile)
    cuisine = (profile.get("cuisine_preferences") or "").split(",")[0].strip().lower() or None
    plan = tracking.plan_day(targets, diet, profile.get("allergies") or "", cuisine)
    return render_template("planner.html", plan=plan, targets=targets, diet=diet,
                           allergies=profile.get("allergies") or "", cuisine=cuisine or "",
                           today=tracking.today(), meal_types=tracking.MEAL_TYPES)


@bp.route("/api/planner", methods=["POST"])
@onboarded_required
def api_planner():
    p = request.get_json(silent=True) or {}
    profile = g.profile
    requested = p.get("diet")
    if requested is not None and requested not in ("vegetarian", "eggetarian", "nonveg", "vegan"):
        return jsonify({"ok": False, "error": "Choose a valid dietary preference."}), 400
    diet = _diet_for(profile, requested)
    cuisine = (p.get("cuisine") or "").strip().lower() or None
    if "cuisine" in p and not p.get("cuisine"):
        cuisine = None
    elif cuisine not in (None, "north", "south", "west", "east", "indian", "mixed") and len(cuisine) > 20:
        cuisine = None
    include_supplements = bool(p.get("include_supplements"))
    targets = tracking.effective_targets(g.user["id"], profile)
    plan = tracking.plan_day(targets, diet, profile.get("allergies") or "", cuisine, include_supplements)
    return jsonify({"ok": True, "plan": plan})
