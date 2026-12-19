import pytest

from types import SimpleNamespace

import pytest

from src import db, turso
from src.turso import Cursor, Row, TursoConnection, normalize_url


class _FakeRow:
    def __init__(self, values):
        self._values = tuple(values)

    def astuple(self):
        return self._values


class _FakeResult:
    def __init__(self, columns=(), rows=(), last=None, affected=0):
        self.columns = tuple(columns)
        self._rows = [_FakeRow(r) for r in rows]
        self.last_insert_rowid = last
        self.rows_affected = affected

    def __iter__(self):
        return iter(self._rows)


class _FakeClient:
    def __init__(self):
        self.calls = []
        self.batches = []
        self.meta_value = None

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if sql.strip().upper().startswith("SELECT VALUE FROM APP_META"):
            rows = [(self.meta_value,)] if self.meta_value else []
            return _FakeResult(("value",), rows)
        if sql.strip().upper().startswith("INSERT INTO APP_META"):
            self.meta_value = params[-1]
            return _FakeResult()
        if "SELECT id, name" in sql:
            return _FakeResult(("id", "name"), [(1, "Dal"), (2, "Roti")])
        return _FakeResult(last=7, affected=1)

    def batch(self, stmts):
        self.batches.append(list(stmts))
        results = []
        for statement in stmts:
            if not isinstance(statement, tuple):
                results.append(_FakeResult())
                continue
            sql, params = statement
            if sql.strip().upper().startswith("SELECT") and params:
                results.append(_FakeResult(("value",), [(params[0],)]))
            else:
                results.append(_FakeResult())
        return results


def test_normalize_url_and_row_access():
    assert normalize_url("libsql://poshtik.turso.io") == "https://poshtik.turso.io"
    assert normalize_url("https://poshtik.turso.io") == "https://poshtik.turso.io"
    row = Row(("id", "name"), (3, "Idli"))
    assert row["id"] == 3 and row["name"] == "Idli"
    assert row[0] == 3
    assert list(row) == [3, "Idli"]
    assert dict(row) == {"id": 3, "name": "Idli"}


def test_turso_configuration_requires_valid_url_and_token():
    assert db._turso_config(SimpleNamespace(config={
        "TURSO_DATABASE_URL": "",
        "TURSO_AUTH_TOKEN": "",
    })) is None
    assert db._turso_config(SimpleNamespace(config={
        "TURSO_DATABASE_URL": "libsql://food.turso.io",
        "TURSO_AUTH_TOKEN": "secret",
    })) == ("libsql://food.turso.io", "secret")
    for config in (
        {"TURSO_DATABASE_URL": "libsql://food.turso.io", "TURSO_AUTH_TOKEN": ""},
        {"TURSO_DATABASE_URL": "", "TURSO_AUTH_TOKEN": "secret"},
        {"TURSO_DATABASE_URL": "sqlite:///local.db", "TURSO_AUTH_TOKEN": "secret"},
    ):
        with pytest.raises(ValueError, match="Turso requires both"):
            db._turso_config(SimpleNamespace(config=config))


def test_cursor_maps_turso_types_and_params():
    client = _FakeClient()
    conn = TursoConnection(client)
    cur = conn.execute("SELECT id, name FROM foods", (True, None, "dal"))
    assert isinstance(cur, Cursor)
    rows = cur.fetchall()
    assert [dict(r) for r in rows] == [{"id": 1, "name": "Dal"}, {"id": 2, "name": "Roti"}]
    assert client.calls[0][1] == [1, None, "dal"]


def test_turso_query_batch_returns_each_result_in_order():
    client = _FakeClient()
    conn = TursoConnection(client)
    results = conn.query_batch([
        ("SELECT ? AS value", (True,)),
        ("SELECT ? AS value", ("second",)),
    ])
    assert [[row["value"] for row in result] for result in results] == [[1], ["second"]]
    assert client.batches[-1] == [
        ("SELECT ? AS value", [1]),
        ("SELECT ? AS value", ["second"]),
    ]


def test_turso_seeds_once_and_skips_unchanged_seed(monkeypatch):
    from src.app import create_app

    client = _FakeClient()
    conn = TursoConnection(client)
    monkeypatch.setattr(turso, "connect", lambda url, token=None: conn)

    config = {
        "TESTING": True,
        "DATABASE": "unused.db",
        "SECRET_KEY": "test",
        "GEMINI_API_KEY": "",
        "TURSO_DATABASE_URL": "libsql://poshtik-test.turso.io",
        "TURSO_AUTH_TOKEN": "token",
    }
    create_app(config)
    assert client.batches, "schema should be sent in one batch"
    seed_batches = [b for b in client.batches if b and "INSERT INTO foods" in b[0][0]]
    assert len(seed_batches) == 1 and len(seed_batches[0]) > 50

    create_app(config)
    seed_batches = [b for b in client.batches if b and "INSERT INTO foods" in b[0][0]]
    assert len(seed_batches) == 1, "unchanged seed should not be re-upserted on cold start"
