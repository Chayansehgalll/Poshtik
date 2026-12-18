"""Indian food composition database: seeding, search and matching."""
from __future__ import annotations

import json
import re
import unicodedata
from difflib import SequenceMatcher

from src.data.foods_seed import F
from src.services.nutrition import NUTRIENTS, scale_nutrients

SOURCE_DEFAULT = ("ICMR-NIN IFCT 2017 & USDA FoodData Central (curated reference values, rounded)", "IFCT 2017; USDA FDC")
KEY_ALIASES = {
    "niacin": "vit_b3_mg", "fiber": "fiber_g", "added_sugar": "added_sugar_g",
    "sat_fat": "sat_fat_g", "mono_fat": "mono_fat_g", "poly_fat": "poly_fat_g",
    "b12": "vit_b12_ug", "folate": "folate_ug", "potassium": "potassium_mg",
}

CATEGORY_LABELS = {
    "bread": "Breads", "rice": "Rice & rice dishes", "grain": "Grains", "flour": "Flours & millets",
    "legume": "Dals & legumes", "dal": "Dal & curries", "dairy": "Dairy & paneer", "egg": "Eggs",
    "meat": "Meat & chicken", "fish": "Fish & seafood", "snack": "Snacks & breakfast", "sweet": "Sweets",
    "fruit": "Fruits", "nut": "Nuts & seeds", "veg": "Vegetables & sabzi", "beverage": "Beverages",
    "fat": "Oils & fats", "condiment": "Chutneys & condiments", "packaged": "Packaged foods",
    "restaurant": "Restaurant dishes",
}


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return text or "food"


def _parse_kv(s: str) -> dict:
    out = {}
    for part in (s or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            k = k.strip()
            if not k or v.strip() == "":
                continue
            out[KEY_ALIASES.get(k, k)] = v.strip()
    return out


def _to_float(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def build_food_from_seed(t) -> dict:
    (name, category, state, diet, cuisine, kcal, protein, carbs, fat, fiber,
     sugar, aliases, hindi, servings_s, micros_s, tags) = t
    servings = []
    for part in (servings_s or "").split(";"):
        if "=" in part:
            unit, grams = part.split("=", 1)
            g = _to_float(grams)
            if g and g > 0:
                servings.append({"label": unit.strip(), "unit": unit.strip(), "grams": g})
    nutrients = {
        "kcal": _to_float(kcal), "protein_g": _to_float(protein), "carbs_g": _to_float(carbs),
        "fat_g": _to_float(fat), "fiber_g": _to_float(fiber), "sugar_g": _to_float(sugar),
    }
    for k, v in _parse_kv(micros_s).items():
        if k in NUTRIENTS:
            nutrients[k] = _to_float(v)
    confidence = "estimated" if category in ("packaged", "restaurant", "streetfood", "sweet") else "reference"
    source, ref = SOURCE_DEFAULT
    if category in ("packaged", "restaurant", "streetfood", "sweet"):
        source = "Composite/restaurant estimate based on typical recipes and IFCT/USDA ingredient values"
    serving_grams = servings[0]["grams"] if servings else 100.0
    search_text = " ".join([name, aliases or "", hindi or ""]).lower()
    return {
        "slug": slugify(name), "name": name, "aliases": aliases or "", "hindi": hindi or "",
        "category": category, "state": state, "diet": diet, "cuisine": cuisine,
        "servings": servings, "serving_grams": serving_grams, "nutrients": nutrients,
        "source": source, "source_ref": ref, "confidence": confidence,
        "tags": tags or "", "search_text": search_text,
    }


def seed_foods(conn) -> int:
    rows = [build_food_from_seed(t) for t in F if t[0]]
    sql = """INSERT INTO foods (slug, name, aliases, hindi, category, state, diet, cuisine,
               servings, serving_grams, nutrients, source, source_ref, confidence, tags, search_text)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(slug) DO UPDATE SET name=excluded.name, aliases=excluded.aliases,
               hindi=excluded.hindi, category=excluded.category, state=excluded.state,
               diet=excluded.diet, cuisine=excluded.cuisine, servings=excluded.servings,
               serving_grams=excluded.serving_grams, nutrients=excluded.nutrients,
               source=excluded.source, source_ref=excluded.source_ref,
               confidence=excluded.confidence, tags=excluded.tags, search_text=excluded.search_text"""
    params = [
        (r["slug"], r["name"], r["aliases"], r["hindi"], r["category"], r["state"], r["diet"],
         r["cuisine"], json.dumps(r["servings"], ensure_ascii=False), r["serving_grams"],
         json.dumps(r["nutrients"], ensure_ascii=False), r["source"], r["source_ref"],
         r["confidence"], r["tags"], r["search_text"])
        for r in rows
    ]
    if hasattr(conn, "executemany"):
        conn.executemany(sql, params)
    else:
        for p in params:
            conn.execute(sql, p)
    conn.commit()
    return len(rows)


def row_to_food(row) -> dict:
    if row is None:
        return None
    d = dict(row)
    try:
        d["servings"] = json.loads(d.get("servings") or "[]")
    except Exception:
        d["servings"] = []
    try:
        d["nutrients"] = json.loads(d.get("nutrients") or "{}")
    except Exception:
        d["nutrients"] = {}
    return d


def _all(conn_or_query) -> list[dict]:
    from src.db import query
    return [row_to_food(r) for r in query("SELECT * FROM foods ORDER BY name")]


def get_food(food_id) -> dict | None:
    from src.db import query_one
    return row_to_food(query_one("SELECT * FROM foods WHERE id = ?", (food_id,)))


def all_foods() -> list[dict]:
    return _all(None)


def public_food(f: dict) -> dict:
    """Subset used in templates/JSON (nutrition per 100 g)."""
    n = f["nutrients"]
    return {
        "id": f["id"], "name": f["name"], "aliases": f["aliases"], "hindi": f["hindi"],
        "category": f["category"], "category_label": CATEGORY_LABELS.get(f["category"], f["category"]),
        "state": f["state"], "diet": f["diet"], "cuisine": f["cuisine"], "servings": f["servings"],
        "serving_grams": f["serving_grams"], "nutrients": n, "kcal": n.get("kcal"),
        "protein_g": n.get("protein_g"), "carbs_g": n.get("carbs_g"), "fat_g": n.get("fat_g"),
        "fiber_g": n.get("fiber_g"), "source": f["source"], "source_ref": f["source_ref"],
        "confidence": f["confidence"], "tags": f["tags"],
    }


def search_foods(q: str = "", category: str | None = None, limit: int = 40) -> list[dict]:
    foods = all_foods()
    qn = normalize_name(q)
    tokens = [t for t in qn.split() if t]
    scored = []
    for f in foods:
        if category and f["category"] != category:
            continue
        if not tokens:
            scored.append((1.0, f))
            continue
        hay = normalize_name(" ".join([f["name"], f["aliases"] or "", f["hindi"] or "", f["category"] or ""]))
        h_tokens = set(hay.split())
        if qn in hay:
            score = 10.0 + (3 if hay.startswith(qn) else 0)
        else:
            overlap = sum(1 for t in tokens if any(t in ht or ht in t for ht in h_tokens))
            if overlap == 0:
                continue
            score = overlap / len(tokens) * 5 + SequenceMatcher(None, qn, normalize_name(f["name"])).ratio()
        if score >= 1.5:
            scored.append((score, f))
    scored.sort(key=lambda x: (-x[0], x[1]["name"]))
    return [public_food(f) for _, f in scored[:limit]]


def normalize_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    stop = {"with", "and", "the", "of", "a", "an", "one", "fresh", "homemade", "cooked", "raw", "plain"}
    return " ".join(t for t in s.split() if t and t not in stop)


def match_food(name: str, threshold: float = 0.62) -> dict | None:
    """Match an AI/free-text food name to the verified database."""
    qn = normalize_name(name)
    if not qn:
        return None
    foods = all_foods()
    best, best_score = None, 0.0
    q_tokens = set(qn.split())
    raw_l = (name or "").lower()
    for f in foods:
        cands = [f["name"]] + [a for a in re.split(r"[;,]", f["aliases"] or "") if a.strip()]
        for cand in cands:
            cn = normalize_name(cand)
            if not cn:
                continue
            if cn == qn:
                return f
            c_tokens = set(cn.split())
            inter = q_tokens & c_tokens
            union = q_tokens | c_tokens
            jaccard = len(inter) / len(union) if union else 0
            seq = SequenceMatcher(None, qn, cn).ratio()
            score = 0.55 * jaccard + 0.45 * seq
            # state mismatch should not favour raw over cooked
            if f["state"] == "raw" and ("cooked" in raw_l or "boiled" in raw_l or "curry" in raw_l):
                score -= 0.15
            if score > best_score:
                best, best_score = f, score
    return best if best_score >= threshold else None


def lookup_with_nutrition(name: str, grams: float) -> tuple[dict | None, dict]:
    """If matched in DB return (food, scaled nutrients) else (None, {})."""
    f = match_food(name)
    if not f:
        return None, {}
    return f, scale_nutrients(f["nutrients"], grams)
