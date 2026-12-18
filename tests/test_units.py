import pytest

from src.services.units import to_grams, normalize_unit, UnitError, resolve_sizes


ROTI = {"name": "Roti (whole wheat)", "serving_grams": 40,
        "servings": [{"unit": "roti", "grams": 40}, {"unit": "piece", "grams": 40}]}
MILK = {"name": "Milk (toned)"}
DAL = {"name": "Mixed vegetable sabzi (cooked)"}


def test_grams_and_kg():
    assert to_grams(100, "g")[0] == 100
    assert to_grams(1.5, "kg")[0] == 1500


@pytest.mark.parametrize("qty,unit,food,expected", [
    (1, "katori", DAL, 150.0),
    (2, "katori", DAL, 300.0),
    (1, "medium_bowl", DAL, 180.0),
    (1, "small_bowl", DAL, 100.0),
    (1, "large_bowl", DAL, 250.0),
    (1, "glass", DAL, 240.0),
    (1, "cup", DAL, 200.0),
    (1, "tsp", DAL, 5.0),
    (1, "tbsp", DAL, 15.0),
    (1, "plate", DAL, 350.0),
])
def test_indian_household_measures(qty, unit, food, expected):
    grams, _ = to_grams(qty, unit, food)
    assert grams == pytest.approx(expected)


def test_custom_user_sizes():
    grams, warn = to_grams(1, "katori", DAL, user_sizes={"katori_ml": 200})
    assert grams == pytest.approx(200)
    assert "200" in warn


def test_density_for_liquids():
    assert to_grams(1, "glass", None)[0] == 240
    g, _ = to_grams(1, "glass", MILK)
    assert g == pytest.approx(240 * 1.03, abs=0.2)
    g2, _ = to_grams(100, "ml", MILK)
    assert g2 == pytest.approx(103, abs=0.5)
    # semi-liquid dal has approximate density 1.05
    g3, w3 = to_grams(1, "katori", {"name": "Dal (toor, cooked)"})
    assert g3 == pytest.approx(150 * 1.05, abs=0.2)
    assert w3 and "katori" in w3.lower()


def test_piece_roti_uses_food_servings():
    assert to_grams(2, "roti", ROTI)[0] == pytest.approx(80)
    assert to_grams(1, "piece", ROTI)[0] == pytest.approx(40)
    assert to_grams(1, "serving", ROTI)[0] == pytest.approx(40)


def test_piece_without_serving_data_errors():
    with pytest.raises(UnitError):
        to_grams(1, "piece", DAL)
    with pytest.raises(UnitError):
        to_grams(1, "piece", None)


def test_invalid_quantity_and_unit():
    with pytest.raises(UnitError):
        to_grams(0, "g")
    with pytest.raises(UnitError):
        to_grams(-2, "g")
    with pytest.raises(UnitError):
        to_grams("abc", "g")
    with pytest.raises(UnitError):
        to_grams(1, "bucket")


def test_normalize_unit_aliases():
    assert normalize_unit("Katoris") == "katori"
    assert normalize_unit("bowl") == "medium_bowl"
    assert normalize_unit("TABLESPOONS") == "tbsp"
    assert normalize_unit(None) == "g"
    assert normalize_unit("grams") == "g"


def test_resolve_sizes_ignores_bad_values():
    s = resolve_sizes({"katori_ml": 0, "glass_ml": None, "bowl_ml": 220})
    assert s["katori_ml"] == 150
    assert s["glass_ml"] == 240
    assert s["medium_bowl_ml"] == 220
