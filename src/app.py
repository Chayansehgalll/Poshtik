"""Application factory."""
from __future__ import annotations

import os
import secrets
import tempfile
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, g, render_template, request, jsonify, session, abort

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from src import db as dbmod
from src.routes.helpers import load_user
from src.services.nutrition import NUTRIENTS

APP_NAME = "Poshtik"


def _secret_key(instance_path: Path) -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = instance_path / ".secret_key"
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_hex(32)
    key_file.write_text(key)
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


def _instance_dir(app: Flask) -> Path:
    override = os.environ.get("POSHTIK_INSTANCE_DIR")
    if override:
        return Path(override)
    # Serverless platforms (Vercel) have a read-only app directory; only /tmp is writable.
    if os.environ.get("VERCEL"):
        return Path(tempfile.gettempdir()) / "poshtik"
    return Path(app.instance_path)


def create_app(test_config: dict | None = None) -> Flask:
    is_vercel = bool(os.environ.get("VERCEL"))
    if is_vercel and not os.environ.get("SECRET_KEY", "").strip():
        raise RuntimeError("Set a stable SECRET_KEY environment variable on Vercel.")

    app = Flask(__name__, template_folder="templates", static_folder="static")
    instance_path = _instance_dir(app)
    instance_path.mkdir(parents=True, exist_ok=True)
    app.config.update(
        SECRET_KEY=_secret_key(instance_path),
        DATABASE=os.environ.get("DATABASE") or str(instance_path / "annapurna.db"),
        MAX_CONTENT_LENGTH=9 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        GEMINI_API_KEY=os.environ.get("GEMINI_API_KEY", ""),
        TURSO_DATABASE_URL=os.environ.get("TURSO_DATABASE_URL", ""),
        TURSO_AUTH_TOKEN=os.environ.get("TURSO_AUTH_TOKEN", ""),
    )
    if test_config:
        app.config.update(test_config)
    turso_config = dbmod._turso_config(app)
    if is_vercel and not turso_config:
        raise RuntimeError(
            "Configure TURSO_DATABASE_URL and TURSO_AUTH_TOKEN on Vercel; "
            "local SQLite cannot safely persist serverless user data."
        )
    if not turso_config:
        Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)

    dbmod.init_db(app)
    dbmod.init_app(app)

    from src.routes import auth, onboarding, dashboard, meals, ai, weight, recipes, reports, settings, exercise
    for bp in (auth.bp, onboarding.bp, dashboard.bp, meals.bp, ai.bp, weight.bp, recipes.bp,
               reports.bp, settings.bp, exercise.bp):
        app.register_blueprint(bp)

    @app.before_request
    def before():
        load_user()
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            token = request.headers.get("X-CSRF-Token") or request.form.get("_csrf")
            if not token or token != session.get("_csrf"):
                if request.path.startswith("/api/"):
                    return jsonify({"ok": False, "error": "Invalid or missing security token. Refresh the page."}), 400
                abort(400)
        if request.endpoint and request.endpoint.startswith("static"):
            return None
        return None

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' https://cdn.jsdelivr.net; connect-src 'self'; font-src 'self'; frame-ancestors 'none'")
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    def csrf_token():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_urlsafe(32)
        return session["_csrf"]

    @app.context_processor
    def inject():
        from src.services.tracking import today as _today, user_sizes
        prof = g.get("profile")
        return {
            "csrf_token": csrf_token, "app_name": APP_NAME, "user": g.get("user"),
            "profile": prof, "NUTRIENTS": NUTRIENTS, "CURRENT_YEAR": 2026,
            "today": _today(), "sizes": user_sizes(prof),
        }

    @app.template_filter("n0")
    def n0(v):
        try:
            return f"{float(v):,.0f}"
        except (TypeError, ValueError):
            return "—"

    @app.template_filter("n1")
    def n1(v):
        try:
            return f"{float(v):,.1f}"
        except (TypeError, ValueError):
            return "—"

    @app.template_filter("coach_text")
    def coach_text(v):
        from src.services.gemini import format_coach_text
        return format_coach_text(v)

    @app.errorhandler(404)
    def not_found(e):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Not found"}), 404
        return render_template("error.html", code=404, message="We couldn't find that page."), 404

    @app.errorhandler(413)
    def too_large(e):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Image is too large (max 8 MB)."}), 413
        return render_template("error.html", code=413, message="That file is too large."), 413

    @app.errorhandler(500)
    def server_error(e):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Something went wrong on our side. Please try again."}), 500
        return render_template("error.html", code=500, message="Something went wrong. Please try again."), 500

    return app
