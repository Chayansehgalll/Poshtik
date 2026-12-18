"""Deterministic nutrition science engine.

Energy: Mifflin-St Jeor (1990) + standard activity factors.
Micronutrient reference values: ICMR-NIN Recommended Dietary Allowances
(2020) for Indian adults, with AI values where an RDA is not published.
Everything here is deterministic and unit-tested.
"""
from __future__ import annotations

from datetime import date

KCAL_PER_KG = 7700  # widely used approximation; NOT an exact prediction

ACTIVITY_LEVELS = {
    "sedentary": {"label": "Sedentary (little or no exercise)", "factor": 1.2},
    "light": {"label": "Lightly active (1-3 days/week)", "factor": 1.375},
    "moderate": {"label": "Moderately active (3-5 days/week)", "factor": 1.55},
    "very": {"label": "Very active (6-7 days/week)", "factor": 1.725},
    "extra": {"label": "Extremely active (physical job / 2x training)", "factor": 1.9},
}

GOALS = {
    "lose": "Lose weight",
    "gain": "Gain weight",
    "maintain": "Maintain weight",
    "muscle": "Build muscle",
    "recomp": "Lose fat while preserving/building muscle",
}

DIETS = {
    "vegetarian": "Vegetarian",
    "eggetarian": "Eggetarian",
    "nonveg": "Non-vegetarian",
    "vegan": "Vegan",
}

# key -> (label, unit, group)
NUTRIENTS = {
    "kcal": ("Calories", "kcal", "macro"),
    "protein_g": ("Protein", "g", "macro"),
    "carbs_g": ("Carbohydrates", "g", "macro"),
    "fat_g": ("Total fat", "g", "macro"),
    "sat_fat_g": ("Saturated fat", "g", "macro"),
    "mono_fat_g": ("Monounsaturated fat", "g", "macro"),
    "poly_fat_g": ("Polyunsaturated fat", "g", "macro"),
    "fiber_g": ("Dietary fibre", "g", "macro"),
    "sugar_g": ("Total sugar", "g", "macro"),
    "added_sugar_g": ("Added sugar", "g", "macro"),
    "cholesterol_mg": ("Cholesterol", "mg", "macro"),
    "vit_a_ug": ("Vitamin A", "µg", "vitamin"),
    "vit_b1_mg": ("Vitamin B1 (Thiamine)", "mg", "vitamin"),
    "vit_b2_mg": ("Vitamin B2 (Riboflavin)", "mg", "vitamin"),
    "vit_b3_mg": ("Vitamin B3 (Niacin)", "mg", "vitamin"),
    "vit_b5_mg": ("Vitamin B5 (Pantothenic acid)", "mg", "vitamin"),
    "vit_b6_mg": ("Vitamin B6", "mg", "vitamin"),
    "biotin_ug": ("Vitamin B7 (Biotin)", "µg", "vitamin"),
    "folate_ug": ("Vitamin B9 (Folate)", "µg", "vitamin"),
    "vit_b12_ug": ("Vitamin B12", "µg", "vitamin"),
    "vit_c_mg": ("Vitamin C", "mg", "vitamin"),
    "vit_d_ug": ("Vitamin D", "µg", "vitamin"),
    "vit_e_mg": ("Vitamin E", "mg", "vitamin"),
    "vit_k_ug": ("Vitamin K", "µg", "vitamin"),
    "calcium_mg": ("Calcium", "mg", "mineral"),
    "iron_mg": ("Iron", "mg", "mineral"),
    "magnesium_mg": ("Magnesium", "mg", "mineral"),
    "potassium_mg": ("Potassium", "mg", "mineral"),
    "sodium_mg": ("Sodium", "mg", "mineral"),
    "zinc_mg": ("Zinc", "mg", "mineral"),
    "phosphorus_mg": ("Phosphorus", "mg", "mineral"),
    "selenium_ug": ("Selenium", "µg", "mineral"),
    "copper_mg": ("Copper", "mg", "mineral"),
    "iodine_ug": ("Iodine", "µg", "mineral"),
}

# ICMR-NIN 2020 RDAs for adults (19-50 y). For 51+ only where RDA differs.
# Values are (male, female). "kind": RDA established requirement, AI adequate
# intake (no RDA published), or limit (upper guidance, not a minimum).
_MICRO_ADULT = {
    "vit_a_ug": (600, 600, "RDA"),
    "vit_b1_mg": (1.2, 1.0, "RDA"),
    "vit_b2_mg": (1.4, 1.1, "RDA"),
    "vit_b3_mg": (16, 12, "RDA"),
    "vit_b5_mg": (5, 5, "AI"),
    "vit_b6_mg": (1.6, 1.6, "RDA"),
    "biotin_ug": (25, 25, "AI"),
    "folate_ug": (200, 200, "RDA"),
    "vit_b12_ug": (2.2, 2.2, "RDA"),
    "vit_c_mg": (80, 65, "RDA"),
    "vit_d_ug": (15, 15, "AI"),
    "vit_e_mg": (10, 10, "RDA"),
    "vit_k_ug": (55, 55, "AI"),
    "calcium_mg": (1000, 1000, "RDA"),
    "iron_mg": (19, 29, "RDA"),
    "magnesium_mg": (340, 310, "RDA"),
    "potassium_mg": (3500, 3500, "AI"),
    "sodium_mg": (2000, 2000, "limit"),
    "zinc_mg": (17, 13, "RDA"),
    "phosphorus_mg": (700, 700, "RDA"),
    "selenium_ug": (40, 30, "RDA"),
    "copper_mg": (1.7, 1.2, "RDA"),
    "iodine_ug": (150, 150, "RDA"),
}

# Additional reference limits (upper guidance) not minimum requirements.
LIMITS = {
    "added_sugar_g": ("Added sugar", "g", "limit"),
    "sat_fat_g": ("Saturated fat", "g", "limit"),
    "cholesterol_mg": ("Cholesterol", "mg", "limit"),
}


def age_from_dob(dob: str | None, fallback_age: int | None = None) -> int:
    if dob:
        try:
            y, m, d = [int(x) for x in dob.split("-")]
            today = date.today()
            years = today.year - y - ((today.month, today.day) < (m, d))
            if 0 < years < 120:
                return years
        except Exception:
            pass
    if fallback_age:
        return int(fallback_age)
    return 30


def compute_bmr(weight_kg: float, height_cm: float, age: int, sex: str) -> float:
    """Mifflin-St Jeor. For non-binary/unspecified sex the midpoint of the
    male/female constants (-78) is used and flagged in notes."""
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    if sex == "male":
        return base + 5
    if sex == "female":
        return base - 161
    return base - 78


def compute_tdee(bmr: float, activity_level: str) -> float:
    factor = ACTIVITY_LEVELS.get(activity_level, ACTIVITY_LEVELS["sedentary"])["factor"]
    return bmr * factor


def micro_targets(age: int, sex: str, flags: dict | None = None) -> dict:
    """Age/sex appropriate targets. flags: pregnancy, breastfeeding, menopause."""
    flags = flags or {}
    idx = 0 if sex == "male" else 1
    out = {}
    for key, (m, f, kind) in _MICRO_ADULT.items():
        target = m if (sex == "male" or sex == "other") else f
        if sex == "other":
            target = round((m + f) / 2, 2)
        if age >= 51 and key == "calcium_mg":
            target = 1200 if (sex != "male") else 1000
        if age >= 51 and key == "iron_mg" and sex == "female":
            target = 19
        if age >= 60 and key == "vit_d_ug":
            target = 20
        out[key] = {"target": target, "kind": kind, "unit": NUTRIENTS[key][1],
                    "label": NUTRIENTS[key][0]}
    if flags.get("pregnancy"):
        out["folate_ug"]["target"] = 500
        out["iron_mg"]["target"] = 35
        out["calcium_mg"]["target"] = 1200
        out["vit_b12_ug"]["target"] = 2.6
        out["zinc_mg"]["target"] = 14
    if flags.get("breastfeeding"):
        out["vit_a_ug"]["target"] = 950
        out["vit_c_mg"]["target"] = 80
        out["calcium_mg"]["target"] = 1200
        out["folate_ug"]["target"] = 300
        out["zinc_mg"]["target"] = 14
    return out


def _round5(x: float) -> int:
    return int(round(x / 5.0) * 5)


def calculate_targets(profile: dict, weight_kg: float | None = None,
                      trend_weight_kg: float | None = None) -> dict:
    """Return a complete, explainable set of daily targets.

    profile keys: sex, dob or age, height_cm, weight_kg, target_weight_kg,
    activity_level, goal, rate_kg_per_week, medical_flags (dict), pregnancy...
    weight_kg overrides profile weight (e.g. latest trend weight).
    """
    flags = profile.get("medical_flags") or {}
    if isinstance(flags, str):
        flags = {}
    age = age_from_dob(profile.get("dob"), profile.get("age"))
    sex = profile.get("sex") or "male"
    height = float(profile.get("height_cm") or 170)
    current = float(weight_kg or profile.get("weight_kg") or 70)
    target_weight = float(profile.get("target_weight_kg") or current)
    goal = profile.get("goal") or "maintain"
    activity = profile.get("activity_level") or "sedentary"
    rate = profile.get("rate_kg_per_week")
    if rate is None:
        rate = 0.75 if goal == "lose" else (0.25 if goal in ("gain", "muscle", "recomp") else 0.0)
    rate = abs(float(rate))
    warnings: list[str] = []
    notes: list[str] = []

    bmr = compute_bmr(current, height, age, sex)
    tdee = compute_tdee(bmr, activity)
    minor = age < 18
    floor = 1500 if sex == "male" else 1200
    if minor:
        floor = max(floor, 1600 if sex == "male" else 1400)
        if goal in ("lose", "recomp") and rate > 0.25:
            warnings.append("For people under 18, weight-loss rates above 0.25 kg/week are not recommended. Rate has been reduced.")
            rate = 0.25
        if goal in ("lose", "recomp"):
            warnings.append("Teenagers should pursue weight goals only with a paediatrician or registered dietitian.")
    if flags.get("pregnancy") or flags.get("breastfeeding"):
        warnings.append("Pregnancy or breastfeeding needs individual medical nutrition advice. Targets here are general references only.")
    if flags.get("eating_disorder"):
        warnings.append("If you have a history of an eating disorder, please use this app alongside a qualified professional.")
    if flags.get("medical_condition"):
        warnings.append("A medical condition may change your nutrition needs. Discuss these targets with your doctor or dietitian.")

    if goal == "lose" and current > target_weight:
        daily_delta = rate * KCAL_PER_KG / 7
        # Flag if the requested rate is aggressive (>1% body weight/wk, >1 kg/wk)
        pct = rate / max(current, 1) * 100
        if pct > 1.0 or rate > 1.0:
            warnings.append(
                f"{rate:.2f} kg/week is faster than the commonly recommended 0.5-1% of body weight per week. "
                "This may be hard to sustain and can cost lean mass.")
        safe_floor = max(floor, 0.85 * bmr, 0.75 * tdee)
        raw_target = tdee - daily_delta
        if raw_target < floor:
            warnings.append(
                f"The requested rate would suggest eating below {int(floor)} kcal/day, which is not recommended. "
                "Your calorie target has been raised to a safer minimum.")
        calorie_target = max(raw_target, safe_floor)
        if daily_delta > 0.25 * tdee:
            warnings.append("The deficit is large (>25% of estimated expenditure). Consider a slower rate and professional guidance.")
        effective_rate = (tdee - calorie_target) * 7 / KCAL_PER_KG
    elif goal == "gain" and current < target_weight or goal == "muscle":
        if minor and rate > 0.5:
            rate = 0.5
        if rate > 0.5:
            warnings.append("Gaining faster than 0.5 kg/week mostly adds fat. The surplus has been capped.")
            rate = 0.5
        daily_delta = rate * KCAL_PER_KG / 7
        calorie_target = min(tdee + daily_delta, tdee + 1000)
        effective_rate = (calorie_target - tdee) * 7 / KCAL_PER_KG
    elif goal == "recomp":
        # Slight deficit for fat loss, high protein, resistance training.
        daily_delta = min(rate, 0.5) * KCAL_PER_KG / 7 if rate > 0 else 200
        safe_floor = max(floor, 0.85 * bmr, 0.75 * tdee)
        calorie_target = max(tdee - daily_delta, safe_floor)
        effective_rate = (tdee - calorie_target) * 7 / KCAL_PER_KG
    else:
        if goal == "lose" and current <= target_weight:
            warnings.append("Your target weight is at or above your current weight, so maintenance calories are shown. Update your goal or target weight.")
        elif goal == "gain" and current >= target_weight and current < target_weight + 0.1 and goal != "muscle":
            warnings.append("Your target weight is at or below your current weight, so maintenance calories are shown.")
        daily_delta = 0.0
        calorie_target = tdee
        effective_rate = 0.0

    calorie_target = _round5(calorie_target)
    tdee_r = _round5(tdee)
    bmi = current / ((height / 100) ** 2)

    # --- Protein (g/kg): documented ranges for goal & activity ---
    ref_weight = current
    if goal in ("lose", "recomp") and bmi >= 30 and target_weight < current:
        ref_weight = max(target_weight, 0.75 * current)
    protein_per_kg = {
        "lose": 1.8, "gain": 1.8, "maintain": 1.2, "muscle": 2.0, "recomp": 2.0,
    }.get(goal, 1.2)
    if activity in ("very", "extra") and goal in ("muscle", "recomp", "lose"):
        protein_per_kg += 0.1
    protein_g = ref_weight * protein_per_kg
    # keep protein at most 35% of calories
    protein_g = min(protein_g, calorie_target * 0.35 / 4)
    protein_g = round(protein_g, 0)

    # --- Fat: 25% kcal, at least 0.6 g/kg, capped at 35% ---
    fat_g = max(calorie_target * 0.25 / 9, 0.6 * ref_weight)
    fat_g = min(fat_g, calorie_target * 0.35 / 9)

    # --- Carbs: remainder, minimum 100 g (adjust fat down if needed) ---
    carbs_g = (calorie_target - protein_g * 4 - fat_g * 9) / 4
    if carbs_g < 100:
        carbs_g = 100
        fat_g = max((calorie_target - protein_g * 4 - carbs_g * 4) / 9, 0)
    fat_g = round(fat_g, 0)
    carbs_g = round(carbs_g, 0)

    fiber_g = round(max(25, 14 * calorie_target / 1000), 0)
    water_ml = int(round(max(2000, min(4500, 35 * current)) / 50.0) * 50)
    if activity in ("very", "extra"):
        water_ml = min(water_ml + 500, 5000)

    micros = micro_targets(age, sex, flags)
    limits = {
        "added_sugar_g": {"target": round(calorie_target * 0.05 / 4), "kind": "limit", "unit": "g", "label": "Added sugar"},
        "sat_fat_g": {"target": round(calorie_target * 0.10 / 9), "kind": "limit", "unit": "g", "label": "Saturated fat"},
        "cholesterol_mg": {"target": 300, "kind": "limit", "unit": "mg", "label": "Cholesterol"},
        "sugar_g": {"target": None, "kind": "none", "unit": "g", "label": "Total sugar"},
    }

    timeline = None
    if goal in ("lose", "gain", "muscle", "recomp") and effective_rate > 0.01:
        diff = abs(target_weight - current)
        if goal in ("lose", "gain") and diff > 0.05:
            weeks = diff / effective_rate
            timeline = {
                "weeks": round(weeks, 1),
                "months": round(weeks / 4.33, 1),
                "estimated_date": _add_weeks(weeks),
            }

    notes.append("BMR uses the Mifflin-St Jeor equation. TDEE multiplies BMR by an activity factor.")
    notes.append("Weekly weight change uses the ~7,700 kcal/kg approximation. Real-world change varies with water, glycogen, and adherence; treat it as an estimate, not a promise.")
    if sex == "other":
        notes.append("Sex was not specified as male/female, so the midpoint of the Mifflin-St Jeor sex constants was used.")
    notes.append("Micronutrient targets use ICMR-NIN 2020 adult reference values; AI marks nutrients without a published RDA. They are not a prescription.")
    if flags:
        notes.append("Personal medical flags were provided; general targets may not apply.")

    return {
        "age": age, "sex": sex, "height_cm": height, "weight_kg": round(current, 1),
        "trend_weight_kg": round(trend_weight_kg, 2) if trend_weight_kg else None,
        "bmi": round(bmi, 1),
        "bmr": int(round(bmr)), "tdee": int(tdee_r), "activity_factor": ACTIVITY_LEVELS.get(activity, ACTIVITY_LEVELS["sedentary"])["factor"],
        "goal": goal, "goal_label": GOALS.get(goal, goal), "requested_rate_kg_week": rate,
        "effective_rate_kg_week": round(effective_rate, 2),
        "daily_delta_kcal": int(round(daily_delta if goal in ("lose", "gain", "muscle") else (tdee - calorie_target) if goal == "recomp" else 0)),
        "calorie_target": calorie_target,
        "targets": {
            "kcal": calorie_target, "protein_g": protein_g, "carbs_g": carbs_g,
            "fat_g": fat_g, "fiber_g": fiber_g, "water_ml": water_ml,
        },
        "micros": micros, "limits": limits,
        "protein_per_kg": protein_per_kg, "ref_weight_kg": round(ref_weight, 1),
        "timeline": timeline, "warnings": warnings, "notes": notes,
        "floors": {"absolute_kcal": floor},
    }


def _add_weeks(weeks: float) -> str:
    from datetime import timedelta
    return (date.today() + timedelta(weeks=weeks)).isoformat()


def aggregate_nutrients(entries: list[dict], keys: list[str] | None = None) -> dict:
    """Sum nutrient dicts. Missing/None values are NOT treated as zero: each
    nutrient also records how many entries had a known value."""
    keys = keys or list(NUTRIENTS.keys())
    totals = {k: 0.0 for k in keys}
    known = {k: 0 for k in keys}
    for e in entries:
        n = e.get("nutrients") or {}
        for k in keys:
            v = n.get(k)
            if v is not None:
                try:
                    totals[k] += float(v)
                    known[k] += 1
                except (TypeError, ValueError):
                    pass
    return {"totals": totals, "known": known, "entry_count": len(entries)}


def status_for(key: str, total: float | None, target_info: dict | None) -> dict:
    """Return target, consumed, remaining, pct for display. None when no
    valid target exists."""
    if not target_info or target_info.get("target") is None:
        return {"target": None, "consumed": total, "remaining": None, "pct": None,
                "kind": (target_info or {}).get("kind", "none")}
    t = float(target_info["target"])
    consumed = float(total or 0)
    kind = target_info.get("kind", "RDA")
    pct = round(consumed / t * 100, 1) if t > 0 else None
    remaining = round(max(t - consumed, 0), 1)
    return {"target": t, "consumed": round(consumed, 1), "remaining": remaining,
            "pct": pct, "kind": kind, "over": round(max(consumed - t, 0), 1)}


def scale_nutrients(per100: dict, grams: float) -> dict:
    factor = float(grams) / 100.0
    out = {}
    for k, v in (per100 or {}).items():
        if v is None:
            out[k] = None
        else:
            try:
                out[k] = round(float(v) * factor, 3)
            except (TypeError, ValueError):
                out[k] = None
    return out
