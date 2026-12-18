import re
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash
from src.db import query_one, execute
from src.routes.helpers import login_required

bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:80]
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        error = None
        if len(name) < 1:
            error = "Please tell us your name so we can personalise your experience."
        elif not EMAIL_RE.match(email):
            error = "That email doesn’t look right. Check for typos and try again."
        elif len(password) < 8:
            error = "Use at least 8 characters so your account stays secure."
        elif query_one("SELECT id FROM users WHERE email=?", (email,)):
            error = "Looks like you already have an account with this email. Try signing in instead."
        if error:
            return render_template("auth.html", mode="signup", error=error, name=name, email=email), 400
        uid = execute("INSERT INTO users (email, name, password_hash) VALUES (?,?,?)",
                      (email, name, generate_password_hash(password)))
        session.clear()
        session["user_id"] = uid
        session.permanent = True
        return redirect(url_for("onboarding.onboarding"))
    if g.get("user"):
        return redirect(url_for("dashboard.home"))
    return render_template("auth.html", mode="signup", error=None)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = query_one("SELECT * FROM users WHERE email=?", (email,))
        if not user or not check_password_hash(user["password_hash"], password):
            return render_template("auth.html", mode="login", error="That email and password combination didn’t match. Please try again.", email=email), 401
        session.clear()
        session["user_id"] = user["id"]
        session.permanent = True
        nxt = request.args.get("next") or ""
        if nxt.startswith("/") and not nxt.startswith("//"):
            return redirect(nxt)
        return redirect(url_for("dashboard.home"))
    if g.get("user"):
        return redirect(url_for("dashboard.home"))
    return render_template("auth.html", mode="login", error=None)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You’re signed out. See you at your next meal.", "info")
    return redirect(url_for("auth.login"))


@bp.route("/")
def landing():
    if g.get("user"):
        profile = g.get("profile")
        if profile and profile.get("onboarded"):
            return redirect(url_for("dashboard.home"))
        return redirect(url_for("onboarding.onboarding"))
    return render_template("landing.html")
