from flask import Blueprint, request, jsonify, g
from src.routes.helpers import onboarded_required
from src.services import tracking, foods as food_svc
from src.services.units import to_grams, normalize_unit, UnitError
from src.services.nutrition import scale_nutrients, NUTRIENTS
from src.db import query_one, execute

bp = Blueprint("meals", __name__)


def _json_error(msg, code=400):
    return jsonify({"ok": False, "error": str(msg)}), code


def _payload():
    return request.get_json(silent=True) or {}


def _add_from_payload(p: dict) -> int:
    uid = g.user["id"]
    meal_type = p.get("meal_type", "lunch")
    log_date = p.get("log_date") or tracking.today()
    if log_date > tracking.today():
        raise ValueError("Cannot log food for a future date")
    if p.get("food_id"):
        food = food_svc.get_food(int(p["food_id"]))
        if not food:
            raise ValueError("Food not found")
        grams = p.get("grams")
        if grams is None and p.get("quantity") is not None:
            grams, _ = to_grams(p["quantity"], normalize_unit(p.get("unit")), food, tracking.user_sizes(g.profile))
        if grams is None:
            grams = food["serving_grams"]
        return tracking.add_entry(
            uid, name=p.get("name") or food["name"], meal_type=meal_type, log_date=log_date,
            food_id=food["id"], grams=float(grams), quantity=p.get("quantity"), unit=p.get("unit"),
            source=p.get("source") or "manual", confidence="reference",
            notes=p.get("notes"),
        )
    # custom / AI entries carry total nutrients for the portion
    n = p.get("nutrients") or {}
    if not n:
        n = {k: p.get(k) for k in ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g") if p.get(k) is not None}
    clean = {}
    for k, v in n.items():
        if k in NUTRIENTS and v is not None:
            try:
                clean[k] = max(0.0, float(v))
            except (TypeError, ValueError):
                pass
    if not clean.get("kcal"):
        raise ValueError("Calories are required")
    grams = p.get("grams")
    if grams is not None and not (0 < float(grams) <= 5000):
        raise ValueError("Portion grams must be between 0 and 5000")
    return tracking.add_entry(
        uid, name=p.get("name") or "Custom food", meal_type=meal_type, log_date=log_date,
        food_id=None, grams=float(grams) if grams else None, quantity=p.get("quantity"),
        unit=p.get("unit"), nutrients=clean, source=p.get("source") or "manual",
        confidence=p.get("confidence") or "estimated", ai_group=p.get("ai_group"), notes=p.get("notes"),
    )


@bp.route("/api/meals/add", methods=["POST"])
@onboarded_required
def add_meal():
    p = _payload()
    try:
        eid = _add_from_payload(p)
    except UnitError as e:
        return _json_error(e)
    except ValueError as e:
        return _json_error(e)
    return jsonify({"ok": True, "id": eid})


@bp.route("/api/meals/add-batch", methods=["POST"])
@onboarded_required
def add_batch():
    p = _payload()
    items = p.get("items") or []
    if not isinstance(items, list) or not items:
        return _json_error("No items to add")
    added = []
    errors = []
    for i, item in enumerate(items[:20]):
        item = dict(item)
        item.setdefault("meal_type", p.get("meal_type", "lunch"))
        item.setdefault("log_date", p.get("log_date") or tracking.today())
        try:
            added.append(_add_from_payload(item))
        except (ValueError, UnitError) as e:
            errors.append(f"Item {i + 1}: {e}")
    if not added:
        return _json_error("; ".join(errors) or "Could not add items")
    return jsonify({"ok": True, "added": len(added), "ids": added, "errors": errors})


@bp.route("/api/meals/<int:entry_id>", methods=["PATCH", "POST"])
@onboarded_required
def update_meal(entry_id):
    p = _payload()
    uid = g.user["id"]
    try:
        entry = tracking.update_entry(uid, entry_id, p)
    except ValueError as e:
        return _json_error(e, 404 if "not found" in str(e).lower() else 400)
    return jsonify({"ok": True, "entry": {"id": entry["id"], "kcal": entry["kcal"]}})


@bp.route("/api/meals/<int:entry_id>", methods=["DELETE"])
@onboarded_required
def delete_meal(entry_id):
    if not tracking.delete_entry(g.user["id"], entry_id):
        return _json_error("Entry not found", 404)
    return jsonify({"ok": True})


@bp.route("/api/meals/<int:entry_id>", methods=["GET"])
@onboarded_required
def get_meal(entry_id):
    e = tracking.get_entry(g.user["id"], entry_id)
    if not e:
        return _json_error("Entry not found", 404)
    return jsonify({"ok": True, "entry": e})


@bp.route("/api/water", methods=["POST"])
@onboarded_required
def add_water():
    p = _payload()
    qty = p.get("ml")
    action = p.get("action", "add")
    uid = g.user["id"]
    if action == "undo":
        row = query_one("SELECT id FROM water_logs WHERE user_id=? AND log_date=? ORDER BY id DESC LIMIT 1",
                        (uid, tracking.today()))
        if row:
            execute("DELETE FROM water_logs WHERE id=?", (row["id"],))
        return jsonify({"ok": True, "water_ml": tracking.water_total(uid, tracking.today())})
    try:
        qty = float(qty)
        if qty <= 0 or qty > 2000:
            raise ValueError("Amount per add must be between 0 and 2000 ml")
        tracking.add_water(uid, qty)
    except (TypeError, ValueError) as e:
        return _json_error(e)
    return jsonify({"ok": True, "water_ml": tracking.water_total(uid, tracking.today())})
