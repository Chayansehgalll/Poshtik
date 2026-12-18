"""Indian household measurement units -> grams/ml.

Conversions are approximations. Katori/bowl/glass sizes vary by household, so
users can override them in their profile. A warning is always returned when an
approximate volume-to-weight conversion is used.
"""
from __future__ import annotations

DEFAULT_SIZES = {
    "katori_ml": 150,       # standard steel katori ~150 ml
    "small_bowl_ml": 100,
    "medium_bowl_ml": 180,
    "large_bowl_ml": 250,
    "glass_ml": 240,
    "cup_ml": 200,          # Indian tea cup ~200 ml (US cup is 240)
    "plate_g": 350,
    "tsp_ml": 5,
    "tbsp_ml": 15,
}

UNIT_LABELS = {
    "g": "grams", "ml": "millilitres", "tsp": "teaspoon", "tbsp": "tablespoon",
    "katori": "katori", "small_bowl": "small bowl", "medium_bowl": "medium bowl",
    "large_bowl": "large bowl", "glass": "glass", "cup": "cup", "roti": "roti",
    "piece": "piece", "slice": "slice", "plate": "plate", "serving": "serving",
}

# approximate density (g/ml) for common liquids
LIQUID_DENSITY = {
    "milk": 1.03, "curd": 1.04, "yogurt": 1.04, "lassi": 1.03, "buttermilk": 1.02,
    "oil": 0.92, "ghee": 0.91, "water": 1.0, "tea": 1.0, "coffee": 1.0,
    "juice": 1.04, "dal": 1.05, "sambar": 1.04, "rasam": 1.02, "curry": 1.05,
    "soup": 1.02, "cream": 1.01,
}


class UnitError(ValueError):
    pass


def resolve_sizes(user_sizes: dict | None = None) -> dict:
    sizes = dict(DEFAULT_SIZES)
    if user_sizes:
        user_sizes = dict(user_sizes)
        if "bowl_ml" in user_sizes and "medium_bowl_ml" not in user_sizes:
            user_sizes["medium_bowl_ml"] = user_sizes["bowl_ml"]
        for k, v in user_sizes.items():
            if k in sizes and v:
                try:
                    val = float(v)
                    if val > 0:
                        sizes[k] = val
                except (TypeError, ValueError):
                    pass
    return sizes


def _find_serving(food: dict | None, unit: str) -> float | None:
    if not food:
        return None
    for s in (food.get("servings") or []):
        u = (s.get("unit") or "").lower()
        label = (s.get("label") or "").lower()
        if u == unit or label == unit or u.startswith(unit + " ") or label.startswith("1 " + unit):
            return float(s.get("grams") or 0) or None
    return None


def _density(food: dict | None) -> float:
    if not food:
        return 1.0
    if food.get("density"):
        try:
            return float(food["density"])
        except (TypeError, ValueError):
            pass
    name = (food.get("name") or "").lower()
    for word, d in LIQUID_DENSITY.items():
        if word in name:
            return d
    return 1.0


def to_grams(quantity: float, unit: str, food: dict | None = None,
             user_sizes: dict | None = None) -> tuple[float, str | None]:
    """Convert quantity + unit to grams. Returns (grams, warning)."""
    try:
        q = float(quantity)
    except (TypeError, ValueError):
        raise UnitError("Quantity must be a number")
    if q <= 0:
        raise UnitError("Quantity must be greater than zero")
    unit = (unit or "g").lower().strip()
    sizes = resolve_sizes(user_sizes)
    warning = None

    if unit in ("g", "gram", "grams", "gm"):
        return round(q, 1), None
    if unit in ("kg", "kilogram", "kilograms"):
        return round(q * 1000, 1), None
    if unit in ("ml", "millilitre", "milliliter", "millilitres"):
        d = _density(food)
        if d != 1.0:
            warning = f"Converted {q:g} ml to {round(q * d, 1):g} g using approximate density {d} g/ml."
        else:
            warning = "Assumed 1 ml = 1 g; this is approximate for foods other than water."
        return round(q * d, 1), warning

    volume_units = {
        "tsp": sizes["tsp_ml"], "tbsp": sizes["tbsp_ml"],
        "katori": sizes["katori_ml"], "small_bowl": sizes["small_bowl_ml"],
        "medium_bowl": sizes["medium_bowl_ml"], "large_bowl": sizes["large_bowl_ml"],
        "glass": sizes["glass_ml"], "cup": sizes["cup_ml"],
    }
    if unit in volume_units:
        ml = q * volume_units[unit]
        d = _density(food)
        grams = round(ml * d, 1)
        label = UNIT_LABELS.get(unit, unit)
        if unit in ("katori", "small_bowl", "medium_bowl", "large_bowl"):
            warning = (f"Assumed 1 {label} = {volume_units[unit]:g} ml. "
                       "Household katori/bowl sizes vary; adjust yours in Settings.")
        elif unit in ("glass", "cup"):
            warning = f"Assumed 1 {label} = {volume_units[unit]:g} ml."
        elif unit in ("tsp", "tbsp"):
            warning = f"Assumed 1 {label} = {volume_units[unit]:g} ml."
        if d != 1.0:
            grams = round(ml * d, 1)
        return grams, warning

    if unit == "plate":
        return round(q * sizes["plate_g"], 1), "A plate is approximated as 350 g; actual portions vary."
    if unit in ("roti", "piece", "slice", "serving"):
        sg = _find_serving(food, unit)
        if sg is None and unit == "serving" and food:
            sg = food.get("serving_grams")
        if sg is None and unit == "piece" and food:
            sg = food.get("serving_grams")
        if sg is None:
            raise UnitError(f"No serving weight is known for '{unit}' for this food. Enter grams instead.")
        return round(q * float(sg), 1), f"Assumed 1 {unit} = {round(float(sg), 1)} g for this food."
    raise UnitError(f"Unsupported unit: {unit}")


def normalize_unit(unit: str | None) -> str:
    u = (unit or "g").lower().strip()
    mapping = {
        "gram": "g", "grams": "g", "gm": "g", "gms": "g",
        "millilitre": "ml", "milliliter": "ml", "millilitres": "ml", "mls": "ml",
        "teaspoon": "tsp", "teaspoons": "tsp", "tsps": "tsp",
        "tablespoon": "tbsp", "tablespoons": "tbsp", "tbsps": "tbsp",
        "bowl": "medium_bowl", "small bowl": "small_bowl", "medium bowl": "medium_bowl",
        "large bowl": "large_bowl", "cup": "cup", "glass": "glass",
        "pieces": "piece", "slices": "slice", "rotis": "roti", "servings": "serving",
        "plates": "plate", "katoris": "katori",
    }
    return mapping.get(u, u)
