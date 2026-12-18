from datetime import date, timedelta

import pytest

from src.db import execute
from src.services import nutrition, tracking


@pytest.fixture()
def uid(app):
    with app.app_context():
        return execute("INSERT INTO users (email, name, password_hash) VALUES (?,?,?)",
                       ("u@example.com", "U", "x"))


def _profile(**kw):
    base = {"sex": "male", "age": 30, "height_cm": 175, "weight_kg": 78, "target_weight_kg": 70,
            "goal": "lose", "rate_kg_per_week": 0.5, "activity_level": "moderate",
            "diet_preference": "vegetarian", "medical_flags": {}, "onboarded": 1}
    base.update(kw)
    return base


def test_add_update_delete_entry_rescales(app, uid):
    with app.app_context():
        t = tracking.today()
        eid = tracking.add_entry(uid, name="Custom poha", meal_type="breakfast", log_date=t,
                                 nutrients={"kcal": 250, "protein_g": 8, "carbs_g": 40, "fat_g": 6}, grams=200)
        e = tracking.get_entry(uid, eid)
        assert e["kcal"] == pytest.approx(250)
        assert e["grams"] == 200
        upd = tracking.update_entry(uid, eid, {"grams": 300})
        assert upd["kcal"] == pytest.approx(375)
        assert upd["protein_g"] == pytest.approx(12)
        upd2 = tracking.update_entry(uid, eid, {"meal_type": "dinner", "name": "Poha"})
        assert upd2["meal_type"] == "dinner"
        assert upd2["name"] == "Poha"
        assert tracking.delete_entry(uid, eid) is True
        assert tracking.get_entry(uid, eid) is None
        assert tracking.delete_entry(uid, eid) is False


def test_add_entry_from_food_id_uses_db_nutrition(app, uid):
    with app.app_context():
        from src.services import foods
        allf = foods.search_foods("rice", limit=1)
        assert allf
        f = allf[0]
        eid = tracking.add_entry(uid, name=f["name"], meal_type="lunch", food_id=f["id"], grams=200)
        e = tracking.get_entry(uid, eid)
        expected = f["kcal"] * 2
        assert e["kcal"] == pytest.approx(expected, rel=0.02)
        assert e["confidence"] == "reference"


def test_validation_errors(app, uid):
    with app.app_context():
        with pytest.raises(ValueError):
            tracking.add_entry(uid, name="Bad", meal_type="lunch", grams=0, nutrients={"kcal": 100})
        with pytest.raises(ValueError):
            tracking.add_entry(uid, name="Bad", meal_type="lunch", grams=100, nutrients={})
        with pytest.raises(ValueError):
            tracking.add_entry(uid, name="Bad", meal_type="lunch", log_date="2999-01-01", grams=100, nutrients={"kcal": 100})
        with pytest.raises(ValueError):
            tracking.add_weight(uid, tracking.today(), weight_kg=5)
        with pytest.raises(ValueError):
            tracking.add_weight(uid, "2999-01-01", weight_kg=70)
        with pytest.raises(ValueError):
            tracking.add_water(uid, 0)


def test_daily_summary_groups_and_totals(app, uid):
    with app.app_context():
        t = tracking.today()
        prof = _profile()
        targets = nutrition.calculate_targets(prof)
        tracking.add_entry(uid, name="Roti", meal_type="breakfast", log_date=t, grams=80,
                           nutrients={"kcal": 220, "protein_g": 6, "carbs_g": 44, "fat_g": 1})
        tracking.add_entry(uid, name="Dal", meal_type="lunch", log_date=t, grams=150,
                           nutrients={"kcal": 180, "protein_g": 10, "carbs_g": 24, "fat_g": 4, "iron_mg": 2})
        tracking.add_water(uid, 250, t)
        s = tracking.daily_summary(uid, t, prof, targets)
        assert s["entry_count"] == 2
        assert s["calories_consumed"] == pytest.approx(400)
        assert s["calories_remaining"] == pytest.approx(targets["targets"]["kcal"] - 400)
        assert s["water_ml"] == pytest.approx(250)
        labels = {m["key"]: m for m in s["meals"]}
        assert [e["name"] for e in labels["breakfast"]["entries"]] == ["Roti"]
        assert labels["lunch"]["totals"]["kcal"] == pytest.approx(180)
        assert labels["dinner"]["entries"] == []
        groups = s["micro_groups"]
        assert any(x["key"] == "iron_mg" for x in groups["mineral"])
        assert any(x["key"] == "sodium_mg" for x in groups["mineral"])
        assert any(x["key"] == "added_sugar_g" for x in groups["limit"])
        assert any(x["key"] == "sugar_g" for x in groups["other"])


def test_weight_trend_and_overview(app, uid):
    with app.app_context():
        today = date.today()
        for i in range(10, -1, -1):
            tracking.add_weight(uid, (today - timedelta(days=i)).isoformat(), weight_kg=80 - (10 - i) * 0.1)
        prof = _profile()
        ov = tracking.weight_overview(uid, prof, nutrition.calculate_targets(prof))
        assert ov["has_data"] is True
        assert ov["current"] == pytest.approx(79.0)
        # last 7 readings average -> trend
        assert ov["trend"] == pytest.approx(79.3, abs=0.001)
        pts = ov["points"]
        assert len(pts) == 11
        assert pts[0]["trend"] == pytest.approx(80.0)
        # profile start weight is 78 kg; recent trend is 79.3 kg
        assert ov["total_change"] == pytest.approx(1.3, abs=0.01)
        assert ov["progress_pct"] is not None and 0 <= ov["progress_pct"] <= 100


def test_weight_same_day_upsert(app, uid):
    with app.app_context():
        t = tracking.today()
        tracking.add_weight(uid, t, weight_kg=78.2)
        tracking.add_weight(uid, t, weight_kg=77.9, notes="morning")
        logs = tracking.weight_logs(uid)
        assert len(logs) == 1
        assert logs[0]["weight_kg"] == pytest.approx(77.9)
        assert logs[0]["notes"] == "morning"


def test_waist_inches_convert_to_and_from_stored_centimetres():
    cm = tracking.inches_to_cm(35.4)
    assert cm == pytest.approx(89.9)
    assert tracking.cm_to_inches(cm) == pytest.approx(35.4)


def test_weekly_report_empty_and_with_data(app, uid):
    with app.app_context():
        r = tracking.weekly_report(uid)
        assert len(r["days"]) == 7
        assert r["logged_days"] == 0
        assert r["consistency_score"] == 0
        assert any("No meals" in s for s in r["suggestions"])
        assert r["targets"]["targets"]["kcal"] > 0
        t = tracking.today()
        tracking.add_entry(uid, name="Test meal", meal_type="lunch", log_date=t, grams=100,
                           nutrients={"kcal": 1500, "protein_g": 20, "carbs_g": 150, "fat_g": 60, "fiber_g": 5, "iron_mg": 3})
        r2 = tracking.weekly_report(uid)
        assert r2["logged_days"] == 1
        assert r2["days"][-1]["logged"] is True
        assert r2["avg"]["kcal"] == pytest.approx(1500)
        assert any(g["nutrient"] == "Protein" for g in r2["gaps"])
        assert 0 < r2["consistency_score"] <= 100


def test_plan_day_targets_and_grocery(app, uid):
    with app.app_context():
        prof = _profile()
        targets = nutrition.calculate_targets(prof)
        plan = tracking.plan_day(targets, diet="vegetarian", prefer_cuisine="north")
        assert len(plan["meals"]) == 4
        assert plan["totals"]["kcal"] > 0
        assert plan["grocery_list"]
        names = [g["name"] for g in plan["grocery_list"]]
        assert len(names) == len(set(names))
        assert all("grams" not in g or g["grams"] > 0 for g in plan["grocery_list"])
        veg = tracking.plan_day(targets, diet="vegan")
        for m in veg["meals"]:
            for it in m["items"]:
                assert "nonveg" not in it["name"].lower()


def test_user_sizes_and_profile_roundtrip(app, uid):
    with app.app_context():
        s = tracking.user_sizes({"katori_ml": 200})
        assert s["katori_ml"] == 200
        assert tracking.user_sizes(None)["katori_ml"] == 150
