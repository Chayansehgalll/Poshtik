import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Never hit the real Gemini API from tests unless a test explicitly opts in.
os.environ.setdefault("GEMINI_API_KEY", "")
os.environ.pop("GEMINI_API_KEY", None)

from src.app import create_app  # noqa: E402

# app.py calls load_dotenv() at import; make sure the real key is never used in tests.
os.environ["GEMINI_API_KEY"] = ""

ONBOARD_FORM = {
    "name": "Test User",
    "dob": "1995-06-15",
    "sex": "male",
    "height_cm": "175",
    "weight_kg": "78",
    "target_weight_kg": "70",
    "goal": "lose",
    "rate_kg_per_week": "0.5",
    "activity_level": "moderate",
    "diet_preference": "vegetarian",
    "meals_per_day": "3",
}


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "test.db"),
        "SECRET_KEY": "test-secret",
        "GEMINI_API_KEY": "",
    })
    yield app


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def csrf(client):
    client.get("/signup")
    with client.session_transaction() as sess:
        return sess["_csrf"]


def current_token(client):
    """Read the current session CSRF token (rotates on login/signup/logout)."""
    with client.session_transaction() as sess:
        return sess.get("_csrf", "")


@pytest.fixture()
def fresh(client):
    """Ensure a session token exists and return the current one."""
    client.get("/login")
    tok = current_token(client)
    if not tok:
        client.get("/signup")
        tok = current_token(client)
    return tok


@pytest.fixture()
def user(client, csrf):
    r = client.post("/signup", data={
        "name": "Test User", "email": "t@example.com", "password": "password123", "_csrf": csrf,
    })
    assert r.status_code == 302
    client.get("/onboarding")
    tok = current_token(client)
    assert tok
    r = client.post("/onboarding", data={**ONBOARD_FORM, "_csrf": tok})
    assert r.status_code == 302, r.get_data(as_text=True)[:500]
    return client


@pytest.fixture()
def headers(user):
    return {"X-CSRF-Token": current_token(user)}
