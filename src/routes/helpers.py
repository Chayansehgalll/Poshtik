from functools import wraps
from flask import g, redirect, request, session, url_for, jsonify
from src.db import query_one
from src.services import tracking


def load_user():
    uid = session.get("user_id")
    g.user = None
    g.profile = None
    if uid:
        row = query_one("SELECT id, email, name, created_at FROM users WHERE id=?", (uid,))
        if row:
            g.user = dict(row)
            g.profile = tracking.get_profile(uid)


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not g.get("user"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Not signed in"}), 401
            return redirect(url_for("auth.login", next=request.path))
        return f(*args, **kwargs)
    return wrapper


def onboarded_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not g.get("user"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Not signed in"}), 401
            return redirect(url_for("auth.login", next=request.path))
        if not g.get("profile") or not g.profile.get("onboarded"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "Complete onboarding first"}), 403
            return redirect(url_for("onboarding.onboarding"))
        return f(*args, **kwargs)
    return wrapper
