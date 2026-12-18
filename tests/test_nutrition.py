import pytest

from src.services import nutrition as n


def profile(**kw):
    base = {
        "sex": "male", "age": 30, "height_cm": 175, "weight_kg": 78,
        "target_weight_kg": 70, "activity_level": "moderate", "goal": "lose",
        "rate_kg_per_week": 0.5, "medical_flags": {},
    }
    base.update(kw)
    return base


def test_bmr_mifflin_st_jeor():
    assert n.compute_bmr(78, 175, 30, "male") == pytest.approx(1728.75)
    assert n.compute_bmr(60, 160, 30, "female") == pytest.approx(1289.0)


def test_unknown_sex_uses_average_constant():
    assert n.compute_bmr(70, 170, 30, "other") == pytest.approx(10 * 70 + 6.25 * 170 - 5 * 30 - 78)


def test_tdee_activity_factors():
    assert n.compute_tdee(1700, "sedentary") < n.compute_tdee(1700, "light") < n.compute_tdee(1700, "moderate")
    assert n.compute_tdee(1000, "nonexistent") == pytest.approx(1000 * n.ACTIVITY_LEVELS["sedentary"]["factor"])


def test_loss_target_is_deficit_and_macro_consistent():
    t = n.calculate_targets(profile())
    assert t["bmr"] == pytest.approx(1729, abs=2)
    assert t["tdee"] == pytest.approx(1728.75 * 1.55, abs=3)
    assert t["calorie_target"] < t["tdee"]
    m = t["targets"]
    assert m["kcal"] == t["calorie_target"]
    assert m["kcal"] % 5 == 0
    assert m["kcal"] == pytest.approx(m["protein_g"] * 4 + m["carbs_g"] * 4 + m["fat_g"] * 9, abs=25)
    assert m["protein_g"] >= 70  # ~g/kg for 78 kg
    assert m["fiber_g"] >= 25
    assert m["water_ml"] >= 2000


def test_female_safety_floor():
    t = n.calculate_targets(profile(sex="female", age=25, height_cm=150, weight_kg=45, target_weight_kg=42,
                                   rate_kg_per_week=1.5, activity_level="sedentary"))
    assert t["calorie_target"] >= 1200
    assert any("floor" in w.lower() or "minimum" in w.lower() or "1200" in w for w in t["warnings"])


def test_male_safety_floor():
    t = n.calculate_targets(profile(sex="male", age=50, height_cm=160, weight_kg=55, target_weight_kg=50,
                                   rate_kg_per_week=1.5, activity_level="sedentary"))
    assert t["calorie_target"] >= 1500


def test_aggressive_rate_warning():
    t = n.calculate_targets(profile(rate_kg_per_week=1.5))
    assert any("rate" in w.lower() or "aggressive" in w.lower() or "fast" in w.lower() for w in t["warnings"])
    t2 = n.calculate_targets(profile(rate_kg_per_week=0.5))
    assert not any("aggressive" in w.lower() for w in t2["warnings"])


def test_minor_rate_caps_and_warning():
    t = n.calculate_targets(profile(dob="2012-01-01", age=None, rate_kg_per_week=1.0,
                                   weight_kg=60, target_weight_kg=55))
    assert t["age"] < 18
    assert t["effective_rate_kg_week"] <= 0.25 + 0.02
    assert any("18" in w or "minor" in w.lower() or "adolescent" in w.lower() or "under" in w.lower() for w in t["warnings"])


def test_gain_goal_is_surplus_and_capped():
    t = n.calculate_targets(profile(goal="gain", rate_kg_per_week=0.25, target_weight_kg=85, weight_kg=60))
    assert t["calorie_target"] > t["tdee"]
    assert t["calorie_target"] <= t["tdee"] + 1000 + 5
    assert t["daily_delta_kcal"] > 0


def test_maintain_has_no_delta():
    t = n.calculate_targets(profile(goal="maintain"))
    assert t["daily_delta_kcal"] == 0
    assert t["calorie_target"] == pytest.approx(t["tdee"], abs=5)


def test_pregnancy_flag_adds_note():
    t = n.calculate_targets(profile(sex="female", medical_flags={"pregnancy": True}))
    assert any("medical" in x.lower() or "pregnan" in x.lower() for x in t["notes"] + t["warnings"])


def test_micro_targets_have_rda_and_limits():
    mt = n.micro_targets(30, "male")
    assert mt["vit_c_mg"]["target"] > 0
    assert mt["iron_mg"]["target"] > 0
    mt_f = n.micro_targets(30, "female")
    assert mt_f["iron_mg"]["target"] >= mt["iron_mg"]["target"]
    t = n.calculate_targets(profile())
    assert t["limits"]["added_sugar_g"]["kind"] == "limit"
    assert t["limits"]["sat_fat_g"]["target"] > 0
    assert t["micros"]["calcium_mg"]["kind"] in ("RDA", "AI")
    assert t["micros"]["sodium_mg"]["target"] > 0


def test_aggregate_nutrients_handles_missing_and_unknowns():
    entries = [
        {"nutrients": {"kcal": 100, "protein_g": 5, "iron_mg": 1.2, "fiber_g": None}},
        {"nutrients": {"kcal": 200, "protein_g": 10, "iron_mg": 0.8, "magic": 99}},
    ]
    agg = n.aggregate_nutrients(entries)
    assert agg["totals"]["kcal"] == pytest.approx(300)
    assert agg["totals"]["protein_g"] == pytest.approx(15)
    assert agg["totals"]["iron_mg"] == pytest.approx(2.0)
    assert agg["known"]["iron_mg"] == 2
    assert agg["known"]["kcal"] == 2
    assert "magic" not in agg["totals"]


def test_status_for_states():
    st = n.status_for("protein_g", 60, {"target": 100, "kind": "target"})
    assert st["pct"] == pytest.approx(60)
    assert st["remaining"] == pytest.approx(40)
    assert st["kind"] == "target"
    assert n.status_for("x", 0, {"target": 100, "kind": "target"})["pct"] == 0
    lim = n.status_for("sodium_mg", 2500, {"target": 2000, "kind": "limit"})
    assert lim["pct"] == pytest.approx(125)
    assert lim["over"] == pytest.approx(500)
    assert n.status_for("sugar_g", 20, {"target": None, "kind": "none"})["pct"] is None
    assert n.status_for("sugar_g", 20, None)["target"] is None


def test_scale_nutrients():
    s = n.scale_nutrients({"kcal": 100, "protein_g": 10, "iron_mg": 2, "fiber_g": None}, 50)
    assert s["kcal"] == pytest.approx(50)
    assert s["iron_mg"] == pytest.approx(1.0)
    assert s["fiber_g"] is None


def test_age_from_dob():
    assert 25 <= n.age_from_dob("2000-01-01", None) <= 27
    assert n.age_from_dob(None, 40) == 40
    assert n.age_from_dob("not-a-date", 22) == 22
    assert n.age_from_dob("2015-01-01", 40) < 18
