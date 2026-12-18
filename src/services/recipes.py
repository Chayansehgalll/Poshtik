"""Deterministic recipe nutrition calculation."""
from __future__ import annotations

import json
from src.services.nutrition import NUTRIENTS, scale_nutrients


def _ingredient_per100(ing: dict) -> dict:
    n = ing.get("per100")
    if n is None and isinstance(ing.get("nutrients"), dict):
        n = ing["nutrients"]
    if isinstance(n, str):
        try:
            n = json.loads(n)
        except Exception:
            n = {}
    return n or {}


def calc_recipe(ingredients: list[dict], servings: float = 1, cooked_weight_g: float | None = None) -> dict:
    """ingredients: [{name, grams, per100 or nutrients (per 100 g), ...}].
    Returns totals, total raw weight, per-100g and per-serving nutrition.
    Same inputs always produce the same outputs."""
    servings = float(servings or 1)
    if servings <= 0:
        servings = 1
    totals = {k: 0.0 for k in NUTRIENTS}
    known = {k: 0 for k in NUTRIENTS}
    raw_weight = 0.0
    for ing in ingredients:
        grams = float(ing.get("grams") or 0)
        if grams <= 0:
            continue
        raw_weight += grams
        per100 = _ingredient_per100(ing)
        scaled = scale_nutrients(per100, grams)
        for k in NUTRIENTS:
            v = scaled.get(k)
            if v is not None:
                totals[k] += float(v)
                known[k] += 1
    total_weight = float(cooked_weight_g) if cooked_weight_g and float(cooked_weight_g) > 0 else raw_weight
    if total_weight <= 0:
        total_weight = raw_weight
    per100 = {}
    per_serving = {}
    for k in NUTRIENTS:
        per100[k] = round(totals[k] / total_weight * 100, 3) if total_weight > 0 and known[k] > 0 else None
        per_serving[k] = round(totals[k] / servings, 3) if known[k] > 0 else None
    return {
        "totals": {k: round(v, 3) for k, v in totals.items()},
        "known": known,
        "ingredient_count": len(ingredients),
        "total_raw_weight_g": round(raw_weight, 1),
        "total_weight_g": round(total_weight, 1),
        "servings": servings,
        "serving_weight_g": round(total_weight / servings, 1),
        "per100": per100,
        "per_serving": per_serving,
    }


def portion_nutrition(calc: dict, portion_g: float) -> dict:
    """Scale per-100g recipe values to an actual portion weight."""
    factor = max(float(portion_g or 0), 0) / 100.0
    out = {}
    for k, v in (calc.get("per100") or {}).items():
        out[k] = round(v * factor, 3) if v is not None else None
    return out
