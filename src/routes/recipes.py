import json
from flask import Blueprint, render_template, request, redirect, url_for, flash, g, jsonify, abort
from src.routes.helpers import onboarded_required
from src.services import tracking, foods as food_svc, recipes as recipe_svc
from src.services.nutrition import NUTRIENTS, NUTRIENTS as NUT
from src.db import query, query_one, execute

bp = Blueprint("recipes", __name__)


def _load_recipe(uid: int, rid: int):
    r = query_one("SELECT * FROM recipes WHERE id=? AND user_id=?", (rid, uid))
    if not r:
        return None, [], None
    recipe = dict(r)
    rows = query("SELECT * FROM recipe_ingredients WHERE recipe_id=? ORDER BY id", (rid,))
    ings = []
    for row in rows:
        d = dict(row)
        try:
            d["per100"] = json.loads(d.get("nutrients") or "{}")
        except Exception:
            d["per100"] = {}
        ings.append(d)
    calc = recipe_svc.calc_recipe(ings, recipe["servings"], recipe.get("cooked_weight_g"))
    return recipe, ings, calc


@bp.route("/recipes")
@onboarded_required
def list_recipes():
    uid = g.user["id"]
    rows = query("SELECT * FROM recipes WHERE user_id=? ORDER BY updated_at DESC, id DESC", (uid,))
    items = []
    for r in rows:
        recipe, ings, calc = _load_recipe(uid, r["id"])
        items.append({"recipe": recipe, "ing_count": len(ings), "calc": calc})
    return render_template("recipes.html", items=items)


@bp.route("/recipes/new", methods=["GET", "POST"])
@onboarded_required
def new_recipe():
    uid = g.user["id"]
    if request.method == "POST":
        f = request.form
        name = (f.get("name") or "").strip()[:120]
        errors = []
        if not name:
            errors.append("Recipe name is required.")
        try:
            servings = float(f.get("servings") or 1)
            if not (0.25 <= servings <= 100):
                raise ValueError
        except ValueError:
            servings = 1
            errors.append("Servings must be between 0.25 and 100.")
        try:
            cooked_w = float(f.get("cooked_weight_g")) if (f.get("cooked_weight_g") or "").strip() else None
            if cooked_w is not None and cooked_w <= 0:
                cooked_w = None
        except ValueError:
            cooked_w = None
        food_ids = f.getlist("ing_food_id[]")
        names = f.getlist("ing_name[]")
        grams_l = f.getlist("ing_grams[]")
        states = f.getlist("ing_state[]")
        custom_keys = ["kcal", "protein_g", "carbs_g", "fat_g", "fiber_g"]
        customs = {k: f.getlist(f"ing_{k}100[]") for k in custom_keys}
        ingredients = []
        for i, nm in enumerate(names):
            nm = (nm or "").strip()
            if not nm:
                continue
            try:
                grams = float(grams_l[i]) if i < len(grams_l) and grams_l[i] else 0
            except ValueError:
                grams = 0
            if not (0.1 <= grams <= 5000):
                errors.append(f"Ingredient '{nm}': enter grams between 0.1 and 5000.")
                continue
            fid = None
            if i < len(food_ids) and food_ids[i]:
                try:
                    fid = int(food_ids[i])
                except ValueError:
                    fid = None
            per100 = {}
            if fid:
                food = food_svc.get_food(fid)
                if not food:
                    fid = None
            if fid:
                per100 = food["nutrients"]
                nm = food["name"]
            else:
                for k in custom_keys:
                    v = (customs[k][i] if i < len(customs[k]) else "")
                    try:
                        per100[k] = float(v) if v != "" else None
                    except ValueError:
                        per100[k] = None
                if per100.get("kcal") is None:
                    errors.append(f"Ingredient '{nm}': choose a database food or enter kcal per 100 g.")
                    continue
            state = (states[i] if i < len(states) else "raw") or "raw"
            ingredients.append({"food_id": fid, "name": nm[:120], "grams": float(grams),
                                "state": state[:20], "per100": {k: v for k, v in per100.items() if v is not None}})
        if not ingredients:
            errors.append("Add at least one ingredient with a quantity.")
        if errors:
            return render_template("recipe_form.html", errors=errors, form=f, foods=food_svc.all_foods()), 400
        rid = execute("INSERT INTO recipes (user_id, name, servings, cooked_weight_g, notes, updated_at) VALUES (?,?,?,?,?,datetime('now'))",
                      (uid, name, servings, cooked_w, (f.get("notes") or "").strip()[:400] or None))
        for ing in ingredients:
            execute("INSERT INTO recipe_ingredients (recipe_id, food_id, name, grams, state, nutrients) VALUES (?,?,?,?,?,?)",
                    (rid, ing["food_id"], ing["name"], ing["grams"], ing["state"], json.dumps(ing["per100"], ensure_ascii=False)))
        flash("Recipe saved with calculated nutrition.", "success")
        return redirect(url_for("recipes.recipe_detail", rid=rid))
    return render_template("recipe_form.html", errors=[], form={}, foods=food_svc.all_foods())


@bp.route("/recipes/<int:rid>")
@onboarded_required
def recipe_detail(rid):
    recipe, ings, calc = _load_recipe(g.user["id"], rid)
    if not recipe:
        abort(404)
    return render_template("recipe_detail.html", recipe=recipe, ings=ings, calc=calc,
                           today=tracking.today(), meal_types=tracking.MEAL_TYPES,
                           keys=[k for k in ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g")])


@bp.route("/recipes/<int:rid>/log", methods=["POST"])
@onboarded_required
def log_recipe(rid):
    uid = g.user["id"]
    recipe, ings, calc = _load_recipe(uid, rid)
    if not recipe:
        abort(404)
    f = request.form
    mode = f.get("portion_mode", "grams")
    try:
        if mode == "servings":
            servings = float(f.get("portion_servings") or 0)
            if servings <= 0:
                raise ValueError
            portion_g = calc["serving_weight_g"] * servings
        else:
            portion_g = float(f.get("portion_grams") or 0)
        if not (0 < portion_g <= 5000):
            raise ValueError
        nutrients = recipe_svc.portion_nutrition(calc, portion_g)
        meal_type = f.get("meal_type", "lunch")
        log_date = f.get("log_date") or tracking.today()
        tracking.add_entry(uid, name=f"{recipe['name']} (homemade)", meal_type=meal_type, log_date=log_date,
                           grams=float(round(portion_g, 1)), nutrients=nutrients, source="recipe",
                           confidence="calculated", notes=f"From recipe #{rid} ({recipe['servings']} servings)")
        flash(f"Logged {round(portion_g)} g of {recipe['name']}.", "success")
        return redirect(url_for("dashboard.home", date=log_date))
    except ValueError:
        flash("Enter a valid portion weight or number of servings.", "error")
        return redirect(url_for("recipes.recipe_detail", rid=rid))


@bp.route("/recipes/<int:rid>/delete", methods=["POST"])
@onboarded_required
def delete_recipe(rid):
    execute("DELETE FROM recipes WHERE id=? AND user_id=?", (rid, g.user["id"]))
    flash("Recipe deleted.", "success")
    return redirect(url_for("recipes.list_recipes"))
