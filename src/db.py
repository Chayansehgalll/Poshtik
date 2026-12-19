"""Data layer: local SQLite (stdlib sqlite3) or hosted Turso/libSQL on Vercel."""
from __future__ import annotations

import hashlib
import sqlite3
from flask import current_app, g

from src import turso

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS profiles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    dob TEXT,
    age INTEGER,
    sex TEXT,
    height_cm REAL,
    weight_kg REAL,
    target_weight_kg REAL,
    activity_level TEXT,
    exercise_frequency TEXT,
    exercise_type TEXT,
    daily_steps INTEGER,
    diet_preference TEXT,
    allergies TEXT,
    cuisine_preferences TEXT,
    meals_per_day INTEGER,
    wake_time TEXT,
    sleep_time TEXT,
    goal TEXT,
    rate_kg_per_week REAL DEFAULT 0.75,
    medical_flags TEXT DEFAULT '{}',
    katori_ml REAL DEFAULT 150,
    bowl_ml REAL DEFAULT 180,
    glass_ml REAL DEFAULT 240,
    sequence_sizes TEXT DEFAULT '{}',
    onboarded INTEGER DEFAULT 0,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS foods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    aliases TEXT DEFAULT '',
    hindi TEXT DEFAULT '',
    category TEXT,
    state TEXT,
    diet TEXT,
    cuisine TEXT,
    servings TEXT DEFAULT '[]',
    serving_grams REAL DEFAULT 100,
    density REAL,
    nutrients TEXT DEFAULT '{}',
    source TEXT,
    source_ref TEXT,
    confidence TEXT DEFAULT 'reference',
    tags TEXT DEFAULT '',
    search_text TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_foods_name ON foods(name);
CREATE TABLE IF NOT EXISTS meal_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    log_date TEXT NOT NULL,
    meal_type TEXT NOT NULL DEFAULT 'lunch',
    name TEXT NOT NULL,
    food_id INTEGER,
    quantity REAL,
    unit TEXT,
    grams REAL,
    kcal REAL DEFAULT 0,
    protein_g REAL DEFAULT 0,
    carbs_g REAL DEFAULT 0,
    fat_g REAL DEFAULT 0,
    fiber_g REAL DEFAULT 0,
    nutrients TEXT DEFAULT '{}',
    source TEXT DEFAULT 'manual',
    confidence TEXT DEFAULT 'estimated',
    ai_group TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_entries_user_date ON meal_entries(user_id, log_date);
CREATE TABLE IF NOT EXISTS water_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    log_date TEXT NOT NULL,
    ml REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_water_user_date ON water_logs(user_id, log_date);
CREATE TABLE IF NOT EXISTS weight_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    log_date TEXT NOT NULL,
    weight_kg REAL,
    waist_cm REAL,
    body_fat_pct REAL,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(user_id, log_date)
);
CREATE TABLE IF NOT EXISTS exercise_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    log_date TEXT NOT NULL,
    activity_type TEXT NOT NULL,
    name TEXT NOT NULL,
    duration_min REAL NOT NULL,
    sets INTEGER,
    reps INTEGER,
    load_kg REAL,
    speed_kmh REAL,
    incline_pct REAL,
    intensity TEXT,
    kcal REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_exercise_user_date ON exercise_entries(user_id, log_date);
CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    servings REAL NOT NULL DEFAULT 1,
    cooked_weight_g REAL,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS recipe_ingredients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    food_id INTEGER,
    name TEXT NOT NULL,
    grams REAL NOT NULL,
    state TEXT DEFAULT 'raw',
    nutrients TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS saved_meals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    items TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ai_cache (
    cache_key TEXT PRIMARY KEY,
    kind TEXT,
    response TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    kind TEXT,
    model TEXT,
    prompt_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS coach_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def _turso_config(app) -> tuple[str, str] | None:
    url = (app.config.get("TURSO_DATABASE_URL") or "").strip()
    token = (app.config.get("TURSO_AUTH_TOKEN") or "").strip()
    if not url and not token:
        return None
    if not turso.is_configured(url, token):
        raise ValueError(
            "Turso requires both TURSO_DATABASE_URL (libsql:// or https://) "
            "and TURSO_AUTH_TOKEN."
        )
    return url, token


def get_db():
    if "db" not in g:
        cfg = _turso_config(current_app)
        if cfg:
            g.db = turso.connect(*cfg)
        else:
            conn = sqlite3.connect(current_app.config["DATABASE"])
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def query(sql: str, params: tuple | list = ()) -> list:
    return get_db().execute(sql, params).fetchall()


def query_batch(statements: list[tuple[str, tuple | list]]) -> list[list]:
    db = get_db()
    batch = getattr(db, "query_batch", None)
    if batch:
        return batch(statements)
    return [db.execute(sql, params).fetchall() for sql, params in statements]


def query_one(sql: str, params: tuple | list = ()):
    return get_db().execute(sql, params).fetchone()


def execute(sql: str, params: tuple | list = ()) -> int:
    db = get_db()
    cur = db.execute(sql, params)
    db.commit()
    return cur.lastrowid


def _seed_if_needed(conn) -> None:
    """Seed the food database only when the seed data actually changed.

    This keeps Vercel cold starts fast: the hosted DB is only touched once
    instead of re-upserting every food on every new instance.
    """
    from src.data.foods_seed import F
    from src.services.foods import seed_foods

    digest = hashlib.sha256(repr(F).encode("utf-8")).hexdigest()
    row = conn.execute("SELECT value FROM app_meta WHERE key=?", ("foods_seed_hash",)).fetchone()
    if row is not None and row["value"] == digest:
        return
    seed_foods(conn)
    conn.execute(
        "INSERT INTO app_meta (key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        ("foods_seed_hash", digest),
    )
    conn.commit()


def init_db(app):
    import os
    cfg = _turso_config(app)
    if cfg:
        conn = turso.connect(*cfg)
        conn.executescript(SCHEMA)
        _seed_if_needed(conn)
        return
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    _seed_if_needed(conn)
    conn.close()


def init_app(app):
    app.teardown_appcontext(close_db)
