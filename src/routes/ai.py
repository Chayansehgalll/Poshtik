import json
from datetime import date, timedelta
from flask import Blueprint, request, jsonify, g, render_template, Response, stream_with_context
from src.routes.helpers import onboarded_required
from src.services import gemini, foods as food_svc, tracking
from src.services.nutrition import scale_nutrients, NUTRIENTS
from src.db import execute, query

bp = Blueprint("ai", __name__)

MIME_EXT = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
            "heic": "image/heic", "heif": "image/heif"}


def _err(e: gemini.GeminiError):
    return jsonify({"ok": False, "error": e.message}), e.status


@bp.route("/api/ai/analyze-text", methods=["POST"])
@onboarded_required
def analyze_text():
    p = request.get_json(silent=True) or {}
    text = str(p.get("text") or "").strip()
    if len(text) < 2:
        return jsonify({"ok": False, "error": "Describe what you ate, e.g. '2 rotis, 1 katori dal and curd'."}), 400
    if len(text) > 2000:
        return jsonify({"ok": False, "error": "Description is too long (max 2000 characters)."}), 400
    profile = g.profile or {}
    try:
        analysis = gemini.analyze_text(text, tracking.user_sizes(profile), profile.get("diet_preference"), g.user["id"])
    except gemini.GeminiError as e:
        return _err(e)
    return jsonify({"ok": True, "analysis": analysis})


@bp.route("/api/ai/analyze-image", methods=["POST"])
@onboarded_required
def analyze_image():
    f = request.files.get("image")
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "No image uploaded."}), 400
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    mime = f.mimetype if f.mimetype and f.mimetype.startswith("image/") else MIME_EXT.get(ext)
    if not mime:
        return jsonify({"ok": False, "error": "Unsupported image type. Use JPEG, PNG or WebP."}), 400
    data = f.read()
    if not data:
        return jsonify({"ok": False, "error": "Empty image file."}), 400
    hint = (request.form.get("hint") or "").strip()[:500] or None
    profile = g.profile or {}
    try:
        analysis = gemini.analyze_image(data, mime, hint, tracking.user_sizes(profile),
                                        profile.get("diet_preference"), g.user["id"])
    except gemini.GeminiError as e:
        return _err(e)
    return jsonify({"ok": True, "analysis": analysis})


@bp.route("/api/ai/recalculate", methods=["POST"])
@onboarded_required
def recalculate():
    """Recompute a food item after the user corrects name or grams.
    Database match wins; otherwise scales the user-supplied per-100g estimate."""
    p = request.get_json(silent=True) or {}
    name = str(p.get("name") or "").strip()[:120]
    try:
        grams = float(p.get("grams"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Enter a valid portion in grams."}), 400
    if not (1 <= grams <= 5000):
        return jsonify({"ok": False, "error": "Portion must be between 1 and 5000 g."}), 400
    food = None
    if p.get("food_id"):
        food = food_svc.get_food(int(p["food_id"]))
    if food is None and name:
        food = food_svc.match_food(name)
    if food:
        n = scale_nutrients(food["nutrients"], grams)
        item = {"matched": True, "food_id": food["id"], "db_name": food["name"], "name": name or food["name"],
                "grams": round(grams, 1), "nutrients": n, "source": "database", "data_confidence": "reference",
                "kcal": round(n.get("kcal") or 0, 1), "protein_g": round(n.get("protein_g") or 0, 1),
                "carbs_g": round(n.get("carbs_g") or 0, 1), "fat_g": round(n.get("fat_g") or 0, 1),
                "fiber_g": round(n["fiber_g"], 1) if n.get("fiber_g") is not None else None,
                "data_note": f"Matched to database: {food['name']} ({food['confidence']} values)"}
    elif isinstance(p.get("per100"), dict):
        per100 = {k: v for k, v in p["per100"].items() if k in NUTRIENTS and v is not None}
        n = scale_nutrients(per100, grams)
        item = {"matched": False, "food_id": None, "name": name, "grams": round(grams, 1), "nutrients": n,
                "source": "ai_estimate", "data_confidence": "ai_estimate",
                "kcal": round(n.get("kcal") or 0, 1), "protein_g": round(n.get("protein_g") or 0, 1),
                "carbs_g": round(n.get("carbs_g") or 0, 1), "fat_g": round(n.get("fat_g") or 0, 1),
                "fiber_g": round(n["fiber_g"], 1) if n.get("fiber_g") is not None else None,
                "data_note": "AI estimate — not in the verified database."}
    else:
        return jsonify({"ok": False, "error": "No matching food found. Edit the nutrition values manually."}), 404
    kc = item["kcal"]
    item["kcal_low"] = round(kc * 0.8)
    item["kcal_high"] = round(kc * 1.2)
    return jsonify({"ok": True, "item": item})


def _coach_context(uid: int, profile: dict, targets: dict) -> str:
    today = tracking.today()
    lines = []
    lines.append(f"User profile: age {targets['age']}, sex {targets['sex']}, height {targets['height_cm']} cm, "
                 f"weight {targets['weight_kg']} kg, goal {targets['goal_label']}, diet {profile.get('diet_preference')}, "
                 f"allergies {profile.get('allergies') or 'none'}, cuisines {profile.get('cuisine_preferences') or 'not specified'}.")
    lines.append(f"Daily targets: {targets['calorie_target']} kcal, protein {targets['targets']['protein_g']} g, "
                 f"carbs {targets['targets']['carbs_g']} g, fat {targets['targets']['fat_g']} g, fibre {targets['targets']['fiber_g']} g, "
                 f"water {targets['targets']['water_ml']} ml. Estimated BMR {targets['bmr']}, TDEE {targets['tdee']}.")
    if targets.get("warnings"):
        lines.append("Safety flags: " + " ".join(targets["warnings"]))
    s = tracking.daily_summary(uid, today, profile, targets)
    lines.append(f"Today ({today}): {s['calories_consumed']} kcal consumed, {s['calories_remaining']} remaining; "
                 f"protein {s['totals']['protein_g']} g, carbs {s['totals']['carbs_g']} g, fat {s['totals']['fat_g']} g, "
                 f"fibre {s['totals']['fiber_g']} g, water {s['water_ml']} ml.")
    if s["entries"]:
        lines.append("Today's foods: " + "; ".join(
            f"{e['name']} ({e['grams'] and round(e['grams'])}g, {round(e['kcal'])} kcal)" for e in s["entries"][:15]))
    else:
        lines.append("No foods logged today yet.")
    # last 7 days averages
    for i in range(1, 8):
        d = (date.today() - timedelta(days=i)).isoformat()
        sm = tracking.daily_summary(uid, d, profile, targets)
        if sm["entry_count"]:
            lines.append(f"{d}: {sm['calories_consumed']} kcal, protein {sm['totals']['protein_g']}g, "
                         f"fibre {sm['totals']['fiber_g']}g, fat {sm['totals']['fat_g']}g, carbs {sm['totals']['carbs_g']}g")
    ov = tracking.weight_overview(uid, profile, targets)
    if ov.get("has_data"):
        lines.append(f"Weight: start {ov['start']} kg, current {ov['current']} kg, 7-day trend {ov['trend']} kg, target {ov['target']} kg, "
                     f"weekly change {ov['weekly_change']} kg, monthly change {ov['monthly_change']} kg.")
    rep = tracking.weekly_report(uid)
    if rep["logged_days"]:
        lines.append(f"Past 7 days logged {rep['logged_days']}/7; avg {rep['avg']['kcal']} kcal; gaps: "
                     + (", ".join(g["nutrient"] for g in rep["gaps"]) or "none detected from logged foods"))
    return "\n".join(lines)


@bp.route("/coach")
@onboarded_required
def coach_page():
    uid = g.user["id"]
    targets = tracking.effective_targets(uid, g.profile)
    rows = query("SELECT role, content, created_at FROM coach_messages WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,))
    messages = list(reversed([dict(r) for r in rows]))
    configured = bool(gemini.get_api_key())
    return render_template("coach.html", messages=messages, targets=targets, configured=configured)


@bp.route("/api/coach/reset", methods=["POST"])
@onboarded_required
def coach_reset():
    execute("DELETE FROM coach_messages WHERE user_id=?", (g.user["id"],))
    return jsonify({"ok": True})


@bp.route("/api/coach", methods=["POST"])
@onboarded_required
def coach_ask():
    p = request.get_json(silent=True) or {}
    q = str(p.get("question") or "").strip()
    if len(q) < 2:
        return jsonify({"ok": False, "error": "Type a question first."}), 400
    if len(q) > 1500:
        return jsonify({"ok": False, "error": "Question is too long."}), 400
    uid = g.user["id"]
    targets = tracking.effective_targets(uid, g.profile)
    context = _coach_context(uid, g.profile, targets)
    try:
        answer = gemini.coach_reply(q, context, uid)
    except gemini.GeminiError as e:
        return _err(e)
    execute("INSERT INTO coach_messages (user_id, role, content) VALUES (?,?,?)", (uid, "user", q))
    execute("INSERT INTO coach_messages (user_id, role, content) VALUES (?,?,?)", (uid, "assistant", answer))
    return jsonify({"ok": True, "answer": answer})


def _sse(obj: dict) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


@bp.route("/api/coach/stream", methods=["POST"])
@onboarded_required
def coach_stream():
    p = request.get_json(silent=True) or {}
    q = str(p.get("question") or "").strip()
    if len(q) < 2:
        return jsonify({"ok": False, "error": "Type a question first."}), 400
    if len(q) > 1500:
        return jsonify({"ok": False, "error": "Question is too long."}), 400
    if not gemini.get_api_key():
        return jsonify({"ok": False, "error": "GEMINI_API_KEY is not configured on the server."}), 503
    uid = g.user["id"]
    targets = tracking.effective_targets(uid, g.profile)
    context = _coach_context(uid, g.profile, targets)

    def generate():
        raw = ""
        try:
            for delta in gemini.coach_reply_stream(q, context, uid):
                raw += delta
                yield _sse({"type": "delta", "text": delta})
        except gemini.GeminiError as e:
            yield _sse({"type": "error", "error": e.message})
            return
        except Exception:
            yield _sse({"type": "error", "error": "The coach could not reply right now. Please try again."})
            return
        answer = gemini.format_coach_text(raw) or gemini.COACH_REFUSAL
        execute("INSERT INTO coach_messages (user_id, role, content) VALUES (?,?,?)", (uid, "user", q))
        execute("INSERT INTO coach_messages (user_id, role, content) VALUES (?,?,?)", (uid, "assistant", answer))
        yield _sse({"type": "done", "answer": answer})

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
