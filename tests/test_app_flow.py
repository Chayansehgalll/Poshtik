from datetime import date

import pytest

from src.app import create_app


def test_public_pages_load(client):
    assert client.get("/").status_code == 200
    assert client.get("/login").status_code == 200
    assert client.get("/signup").status_code == 200
    assert client.get("/nope").status_code == 404


def test_mobile_navigation_includes_exercise_and_labeled_meal_action(user):
    dashboard = user.get("/dashboard").get_data(as_text=True)
    assert '<a href="/exercise"' in dashboard
    assert "<span>Add meal</span>" in dashboard

    exercise = user.get("/exercise").get_data(as_text=True)
    assert '<a href="/exercise" class="active">' in exercise


def test_static_assets_do_not_load_user_from_database(client, monkeypatch):
    import src.app as app_module

    def fail_if_loaded():
        pytest.fail("Static assets should not load user data.")

    monkeypatch.setattr(app_module, "load_user", fail_if_loaded)
    response = client.get("/static/style.css")
    assert response.status_code == 200


def test_vercel_requires_stable_session_key_and_turso(monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("POSHTIK_INSTANCE_DIR", str(tmp_path))
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("TURSO_DATABASE_URL", raising=False)
    monkeypatch.delenv("TURSO_AUTH_TOKEN", raising=False)

    with pytest.raises(RuntimeError, match="stable SECRET_KEY"):
        create_app({"TESTING": True})

    monkeypatch.setenv("SECRET_KEY", "stable-test-key")
    with pytest.raises(RuntimeError, match="TURSO_DATABASE_URL"):
        create_app({"TESTING": True})


def test_api_requires_login(client):
    r = client.get("/api/summary")
    assert r.status_code == 401
    r = client.post("/api/meals/add", json={})
    assert r.status_code == 400  # CSRF check runs first
    r = client.get("/dashboard")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_csrf_required_for_mutations(user):
    r = user.post("/api/meals/add", json={"name": "x", "nutrients": {"kcal": 100}})
    assert r.status_code == 400
    assert "security token" in r.get_json()["error"].lower()
    r = user.post("/weight", data={"weight_kg": "70"})
    assert r.status_code == 400


def test_signup_validation_and_login_flow(client, fresh):
    from conftest import current_token
    tok = fresh
    r = client.post("/signup", data={"name": "", "email": "bad", "password": "short", "_csrf": tok})
    assert r.status_code == 400
    r = client.post("/signup", data={"name": "A", "email": "a@example.com", "password": "password123", "_csrf": tok})
    assert r.status_code == 302 and "/onboarding" in r.headers["Location"]
    client.get("/onboarding")
    tok = current_token(client)
    r = client.post("/signup", data={"name": "A", "email": "a@example.com", "password": "password123", "_csrf": tok})
    assert r.status_code == 400
    r = client.post("/logout", data={"_csrf": "wrong-token"})
    assert r.status_code == 400
    r = client.post("/logout", data={"_csrf": tok})
    assert r.status_code == 302
    assert client.get("/dashboard").status_code == 302
    client.get("/login")
    tok = current_token(client)
    r = client.post("/login", data={"email": "a@example.com", "password": "wrongpass", "_csrf": tok})
    assert r.status_code == 401
    client.get("/login")
    tok = current_token(client)
    r = client.post("/login", data={"email": "a@example.com", "password": "password123", "_csrf": tok})
    assert r.status_code == 302


def test_onboarding_validation_errors(user, fresh):
    tok = fresh
    r = user.post("/onboarding", data={"sex": "male", "_csrf": tok})
    assert r.status_code == 400
    body = r.get_data(as_text=True)
    assert "date of birth or age" in body or "Age must be" in body
    # aggressive rate rejected by server-side validation
    r = user.post("/onboarding", data={"dob": "1995-01-01", "sex": "male", "height_cm": "175", "weight_kg": "78",
                                       "target_weight_kg": "70", "goal": "lose", "rate_kg_per_week": "3",
                                       "activity_level": "moderate", "diet_preference": "vegetarian", "_csrf": tok})
    assert r.status_code == 400


def test_onboarding_minor_and_pregnancy_flags(app, client, fresh):
    from conftest import current_token
    r = client.post("/signup", data={"name": "Minor", "email": "m@example.com", "password": "password123", "_csrf": fresh})
    assert r.status_code == 302
    client.get("/onboarding")
    tok = current_token(client)
    r = client.post("/onboarding", data={
        "name": "Minor", "dob": "2012-05-01", "sex": "female", "height_cm": "155",
        "weight_kg": "50", "target_weight_kg": "48", "goal": "lose", "rate_kg_per_week": "1.0",
        "activity_level": "light", "diet_preference": "vegetarian", "flag_eating_disorder": "on", "_csrf": tok,
    })
    assert r.status_code == 302
    r = client.get("/settings")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "under 18" in body or "paediatrician" in body or "eating disorder" in body.lower()


def test_full_daily_logging_flow(user, csrf, headers):
    r = user.get("/api/foods/search?q=paneer")
    items = r.get_json()["items"]
    assert items
    fid = items[0]["id"]
    r = user.post("/api/meals/add", json={"food_id": fid, "quantity": 1, "unit": "katori", "meal_type": "lunch"}, headers=headers)
    assert r.status_code == 200 and r.get_json()["ok"]
    eid = r.get_json()["id"]
    r = user.patch(f"/api/meals/{eid}", json={"grams": 200, "meal_type": "dinner"}, headers=headers)
    assert r.status_code == 200
    e = user.get(f"/api/meals/{eid}").get_json()["entry"]
    assert e["grams"] == 200 and e["meal_type"] == "dinner" and e["kcal"] > 0
    s = user.get("/api/summary").get_json()
    assert s["calories_consumed"] == round(e["kcal"], 0)
    r = user.post("/api/water", json={"ml": 300}, headers=headers)
    assert r.get_json()["water_ml"] == 300
    r = user.post("/api/water", json={"ml": 200}, headers=headers)
    assert r.get_json()["water_ml"] == 500
    r = user.post("/api/water", json={"action": "undo"}, headers=headers)
    assert r.get_json()["water_ml"] == 300
    r = user.post("/api/water", json={"ml": 99999}, headers=headers)
    assert r.status_code == 400
    r = user.post("/api/meals/add", json={"food_id": fid, "quantity": 1, "unit": "bucket"}, headers=headers)
    assert r.status_code == 400
    r = user.post("/api/meals/add", json={"name": "Future", "nutrients": {"kcal": 100}, "log_date": "2999-01-01"}, headers=headers)
    assert r.status_code == 400
    r = user.delete(f"/api/meals/{eid}", headers=headers)
    assert r.status_code == 200
    assert user.get("/api/summary").get_json()["entry_count"] == 0
    # cross-user isolation
    assert user.get("/api/meals/99999").status_code == 404


def test_batch_add_and_quick_items(user, csrf, headers):
    r = user.post("/api/meals/add-batch", json={"meal_type": "lunch", "items": [
        {"name": "Roti", "grams": 80, "nutrients": {"kcal": 220, "protein_g": 6, "carbs_g": 44, "fat_g": 1}},
        {"name": "Bad", "grams": 1, "nutrients": {"kcal": 0}},
        {"name": "Dal", "grams": 150, "nutrients": {"kcal": 180, "protein_g": 10, "carbs_g": 24, "fat_g": 4}},
    ]}, headers=headers)
    assert r.status_code == 200
    j = r.get_json()
    assert j["added"] == 2 and len(j["errors"]) == 1
    r = user.post("/api/meals/add-batch", json={"items": []}, headers=headers)
    assert r.status_code == 400
    q = user.get("/api/quick-items").get_json()
    assert any(x["name"] == "Roti" for x in q["frequent"]) or any(x["name"] == "Roti" for x in q["recent"])
    d = user.get("/dashboard").get_data(as_text=True)
    assert "Roti" in d and "Dal" in d


def test_weight_page_and_post(user, fresh):
    tok = fresh
    r = user.post("/weight", data={"weight_kg": "77.5", "waist_in": "35.4", "_csrf": tok})
    assert r.status_code == 302
    r = user.get("/weight")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "77.5" in body
    assert "35.4 in" in body
    assert "Waist (in)" in body
    r = user.post("/weight", data={"weight_kg": "5", "_csrf": tok}, follow_redirects=True)
    assert r.status_code == 200


def test_weight_api_accepts_inches(user, headers):
    r = user.post("/api/weight", json={"waist_in": 36}, headers=headers)
    assert r.status_code == 200 and r.get_json()["ok"]
    assert "36.0 in" in user.get("/weight").get_data(as_text=True)
    r = user.post("/api/weight", json={"waist_in": 36, "waist_cm": 91.4}, headers=headers)
    assert r.status_code == 400


def test_reports_and_exports(user, headers):
    user.post("/weight", data={"waist_in": "35.4", "_csrf": headers["X-CSRF-Token"]})
    user.post("/api/meals/add", json={"name": "Poha", "grams": 200, "meal_type": "breakfast",
                                      "nutrients": {"kcal": 270, "protein_g": 6, "carbs_g": 45, "fat_g": 7}}, headers=headers)
    assert user.get("/reports").status_code == 200
    r = user.get("/export/meals.csv")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("text/csv")
    assert "Poha" in r.get_data(as_text=True)
    r = user.get("/export/weight.csv")
    assert r.status_code == 200 and "waist_in" in r.get_data(as_text=True)
    r = user.get("/export/report.csv")
    assert r.status_code == 200 and "Weekly report" in r.get_data(as_text=True)
    r = user.get("/export/data.json")
    assert r.status_code == 200
    j = r.get_json()
    assert j["meals"] and j["profile"]["height_cm"] == 175.0
    assert j["weights"][0]["waist_in"] == 35.4
    assert j["weights"][0]["waist_cm"] == 89.9
    assert "password" not in str(j).lower()


def test_exports_require_auth(client):
    for p in ("/export/meals.csv", "/export/exercise.csv", "/export/weight.csv", "/export/report.csv", "/export/data.json"):
        r = client.get(p)
        assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_ai_endpoints_validate_input(user, headers):
    r = user.post("/api/ai/analyze-text", json={"text": ""}, headers=headers)
    assert r.status_code == 400
    r = user.post("/api/ai/analyze-text", json={"text": "x"}, headers=headers)
    assert r.status_code == 400
    r = user.post("/api/ai/analyze-image", data={}, headers=headers, content_type="multipart/form-data")
    assert r.status_code in (400, 422)
    r = user.post("/api/ai/analyze-image", data={"image": (__import__("io").BytesIO(b"notanimage"), "x.txt")},
                  headers=headers, content_type="multipart/form-data")
    assert r.status_code in (400, 422)
    r = user.post("/api/ai/recalculate", json={"name": "Roti", "grams": 0}, headers=headers)
    assert r.status_code == 400
    # no API key -> either a graceful local fallback answer or a clear service error, never a crash
    r = user.post("/api/coach", json={"question": "hi"}, headers=headers)
    assert r.status_code in (200, 502, 503)
    j = r.get_json()
    assert ("error" in j) or ("answer" in j and j["answer"])


def test_coach_page_and_message_storage(user, headers):
    assert user.get("/coach").status_code == 200
    r = user.post("/api/coach", json={"question": ""}, headers=headers)
    assert r.status_code == 400


def test_coach_stream_requires_key(user, headers):
    r = user.post("/api/coach/stream", json={"question": "How much protein in dal?"}, headers=headers)
    assert r.status_code == 503
    assert r.get_json()["ok"] is False
    r = user.post("/api/coach/stream", json={"question": ""}, headers=headers)
    assert r.status_code == 400


def test_coach_stream_refuses_off_topic(app, user, headers, monkeypatch):
    from src.services import gemini
    monkeypatch.setattr(gemini, "get_api_key", lambda: "test-key")
    r = user.post("/api/coach/stream", json={"question": "Write me a Python script"}, headers=headers)
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "data:" in body
    assert '"type": "done"' in body
    assert gemini.COACH_REFUSAL in body


def test_coach_stream_deltas_and_sanitizes(app, user, headers, monkeypatch):
    import json
    from src.services import gemini

    def fake_stream(question, context, uid=None):
        yield "**Dal** gives "
        yield "protein.\n\n* Eat with rice"

    monkeypatch.setattr(gemini, "get_api_key", lambda: "test-key")
    monkeypatch.setattr(gemini, "coach_reply_stream", fake_stream)
    r = user.post("/api/coach/stream", json={"question": "How much protein in dal?"}, headers=headers)
    assert r.status_code == 200
    events = []
    for line in r.get_data(as_text=True).splitlines():
        if line.startswith("data:"):
            events.append(json.loads(line[5:].strip()))
    deltas = [e for e in events if e["type"] == "delta"]
    assert len(deltas) == 2
    done = [e for e in events if e["type"] == "done"][0]
    assert done["answer"] == "Dal gives protein.\n\n• Eat with rice"
    assert "*" not in done["answer"]


def test_coach_reset_clears_saved_messages(app, user, headers, monkeypatch):
    from src.services import gemini
    monkeypatch.setattr(gemini, "get_api_key", lambda: "test-key")
    monkeypatch.setattr(gemini, "coach_reply", lambda q, ctx, uid=None: "Eat dal and curd.")
    r = user.post("/api/coach", json={"question": "How much protein in dal?"}, headers=headers)
    assert r.status_code == 200
    assert "Eat dal and curd." in user.get("/coach").get_data(as_text=True)
    r = user.post("/api/coach/reset", headers=headers)
    assert r.status_code == 200 and r.get_json()["ok"] is True
    assert "Eat dal and curd." not in user.get("/coach").get_data(as_text=True)


def test_recipes_pages_and_creation(user, fresh, headers):
    tok = fresh
    assert user.get("/recipes").status_code == 200
    r = user.get("/recipes/new")
    assert r.status_code == 200
    r = user.post("/recipes/new", data={
        "_csrf": tok, "name": "Test khichdi", "servings": "2", "description": "simple",
        "ing_name[]": ["Rice (raw)", "Moong dal (raw)"], "ing_grams[]": ["100", "50"],
        "ing_food_id[]": ["", ""], "ing_state[]": ["raw", "raw"],
        "ing_kcal100[]": ["345", "340"], "ing_protein_g100[]": ["7", "24"],
        "ing_carbs_g100[]": ["78", "60"], "ing_fat_g100[]": ["0.6", "1.5"],
        "ing_fiber_g100[]": ["1", "16"],
    })
    assert r.status_code == 302, r.get_data(as_text=True)[:500]
    loc = r.headers["Location"]
    r = user.get(loc)
    assert r.status_code == 200
    assert "Test khichdi" in r.get_data(as_text=True)


def test_standalone_food_browser_removed_but_meal_search_remains(user):
    assert user.get("/foods").status_code == 404
    r = user.get("/api/foods/search?q=dal")
    assert r.status_code == 200 and r.get_json()["items"]
    r = user.get("/api/foods/999999")
    assert r.status_code == 404


def test_weight_page_prefills_and_updates_existing_date(user, headers, app):
    today = date.today().isoformat()
    r = user.get(f"/weight?date={today}")
    assert r.status_code == 200
    assert b'name="weight_kg" step="0.1" min="20" max="400" inputmode="decimal" value="78.0"' in r.data
    r = user.post("/weight", data={
        "_csrf": headers["X-CSRF-Token"], "log_date": today, "weight_kg": "77.4",
        "waist_in": "35.0", "body_fat_pct": "", "notes": "edited",
    })
    assert r.status_code == 302 and f"date={today}" in r.headers["Location"]
    with user.session_transaction() as session:
        uid = session["user_id"]
    with app.app_context():
        from src.db import query, query_one
        rows = query("SELECT * FROM weight_logs WHERE user_id=? AND log_date=?", (uid, today))
        assert len(rows) == 1
        assert rows[0]["weight_kg"] == pytest.approx(77.4)
        assert rows[0]["notes"] == "edited"


def test_settings_update_and_units(user, fresh):
    tok = fresh
    r = user.post("/settings/units", data={"katori_ml": "200", "bowl_ml": "250", "glass_ml": "300", "_csrf": tok})
    assert r.status_code == 302
    r = user.get("/settings")
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and ("200" in body or "250" in body)
    assert user.get("/settings/units").status_code == 200


def test_settings_delete_requires_password_and_confirm(user, fresh):
    tok = fresh
    r = user.post("/settings/delete", data={"password": "wrong", "confirm": "DELETE", "_csrf": tok}, follow_redirects=True)
    assert r.status_code == 200
    r = user.post("/settings/delete", data={"password": "password123", "confirm": "DELETE", "_csrf": tok})
    assert r.status_code == 302
    assert user.get("/api/summary").status_code == 401


def test_security_headers_and_csp(user):
    r = user.get("/dashboard")
    h = r.headers
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in h["Content-Security-Policy"]
    assert "'unsafe-inline'" not in h["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    assert "no-store" in user.get("/api/summary").headers.get("Cache-Control", "")
