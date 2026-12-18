import pytest

from src.services.recipes import calc_recipe, portion_nutrition


def ing(name, grams, kcal, protein=0.0, carbs=0.0, fat=0.0, cost=0.0):
    # per-100g values
    return {"name": name, "grams": grams, "per100": {
        "kcal": kcal, "protein_g": protein, "carbs_g": carbs, "fat_g": fat, "fiber_g": 0,
    }}


def test_calc_recipe_totals_and_per_serving():
    ings = [ing("Rice", 200, 345, 7, 78, 0.6), ing("Dal", 100, 340, 24, 60, 1.5), ing("Ghee", 10, 900, 0, 0, 100)]
    r = calc_recipe(ings, servings=2)
    assert r["total_weight_g"] == pytest.approx(310)
    assert r["servings"] == 2
    assert r["totals"]["kcal"] == pytest.approx(200 * 3.45 + 100 * 3.40 + 10 * 9.0, abs=0.1)
    assert r["per_serving"]["kcal"] == pytest.approx(r["totals"]["kcal"] / 2, abs=0.1)
    assert r["per100"]["kcal"] == pytest.approx(r["totals"]["kcal"] / 310 * 100, abs=0.1)
    assert "fiber_g" not in r["per_serving"] or r["per_serving"]["fiber_g"] >= 0


def test_calc_recipe_deterministic():
    ings = [ing("A", 150, 120, 2, 25, 1), ing("B", 50, 300, 10, 40, 5)]
    a = calc_recipe(ings, servings=3)
    b = calc_recipe(list(reversed(ings)), servings=3)
    assert a["totals"]["kcal"] == pytest.approx(b["totals"]["kcal"])
    assert a["per_serving"]["protein_g"] == pytest.approx(b["per_serving"]["protein_g"])


def test_calc_recipe_handles_zero_grams():
    r = calc_recipe([ing("A", 0, 100)], servings=1)
    assert r["totals"]["kcal"] == 0
    assert r["per100"]["kcal"] in (None, 0)
    assert r["per_serving"]["kcal"] in (None, 0)


def test_custom_cooked_weight():
    ings = [ing("Rice", 100, 345, 7, 78, 0.6)]
    r = calc_recipe(ings, servings=1, cooked_weight_g=250)
    assert r["total_weight_g"] == pytest.approx(250)
    assert r["totals"]["kcal"] == pytest.approx(345, abs=0.1)
    assert r["per100"]["kcal"] == pytest.approx(345 / 250 * 100, abs=0.1)


def test_portion_nutrition_scales():
    ings = [ing("Khichdi", 300, 120, 4, 18, 3)]
    r = calc_recipe(ings, servings=1)
    p = portion_nutrition(r, 150)
    assert p["kcal"] == pytest.approx(r["totals"]["kcal"] / 2, abs=0.1)
    assert p["protein_g"] == pytest.approx(r["totals"]["protein_g"] / 2, abs=0.1)
    p0 = portion_nutrition(r, 0)
    assert p0["kcal"] == 0
