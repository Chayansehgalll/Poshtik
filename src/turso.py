"""Turso (libSQL) connection adapter with a sqlite3-compatible surface.

Local development keeps using stdlib sqlite3. When Turso is configured
(TURSO_DATABASE_URL + TURSO_AUTH_TOKEN), the same SQL runs against the hosted
database so user data survives Vercel cold starts, redeploys and multiple
instances.
"""
from __future__ import annotations

import atexit
import threading
from collections.abc import Mapping

_clients: dict[tuple[str, str], tuple[object, "TursoConnection"]] = {}
_lock = threading.Lock()


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if url.startswith("libsql://"):
        return "https://" + url[len("libsql://"):]
    if url.startswith("http://"):
        return "https://" + url[len("http://"):]
    return url


def is_configured(url: str | None, token: str | None = None) -> bool:
    url = (url or "").strip()
    token = (token or "").strip()
    return bool(url and token and url.startswith(("libsql://", "https://")))


class Row(Mapping):
    """sqlite3.Row-style access by index, name and dict()."""

    __slots__ = ("_columns", "_values", "_index")

    def __init__(self, columns: tuple[str, ...], values: tuple):
        self._columns = tuple(columns)
        self._values = tuple(values)
        self._index = {name: i for i, name in enumerate(self._columns)}

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._values[self._index[key]]
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def keys(self) -> list[str]:
        return list(self._columns)

    def __repr__(self) -> str:
        return f"Row({self._values!r})"


class Cursor:
    def __init__(self, result):
        columns = tuple(getattr(result, "columns", ()) or ())
        self._rows = [Row(columns, tuple(row.astuple())) for row in result]
        self.lastrowid = getattr(result, "last_insert_rowid", None) or 0
        self.rowcount = getattr(result, "rows_affected", 0) or 0

    def fetchall(self) -> list[Row]:
        return list(self._rows)

    def fetchone(self) -> Row | None:
        return self._rows[0] if self._rows else None

    def __iter__(self):
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)


def _clean_params(params) -> list | None:
    if not params:
        return None
    out = []
    for value in params:
        if isinstance(value, bool):
            out.append(int(value))
        elif value is None or isinstance(value, (int, float, str, bytes)):
            out.append(value)
        else:
            out.append(str(value))
    return out


def split_statements(script: str) -> list[str]:
    return [stmt.strip() for stmt in (script or "").split(";") if stmt.strip()]


class TursoConnection:
    """Minimal DB-API-ish wrapper over libsql_client's sync client."""

    def __init__(self, client):
        self._client = client

    def execute(self, sql: str, params: tuple | list = ()) -> Cursor:
        result = self._client.execute(sql, _clean_params(params))
        return Cursor(result)

    def query_batch(self, statements: list[tuple[str, tuple | list]]) -> list[list[Row]]:
        stmts = [(sql, _clean_params(params)) for sql, params in statements]
        if not stmts:
            return []
        return [Cursor(result).fetchall() for result in self._client.batch(stmts)]

    def executescript(self, script: str) -> None:
        stmts = split_statements(script)
        if stmts:
            self._client.batch(stmts)

    def executemany(self, sql: str, seq_of_params) -> None:
        stmts = [(sql, _clean_params(params)) for params in seq_of_params]
        if stmts:
            self._client.batch(stmts)

    def commit(self) -> None:
        return None

    def close(self) -> None:
        return None


def _get_shared(url: str, token: str):
    key = (url, token)
    with _lock:
        if key not in _clients:
            from libsql_client import create_client_sync

            client = create_client_sync(normalize_url(url), auth_token=token or None)
            _clients[key] = (client, TursoConnection(client))
        return _clients[key][1]


def connect(url: str, token: str | None = None) -> TursoConnection:
    return _get_shared(normalize_url(url), (token or "").strip())


def close_all() -> None:
    """Close cached clients (used on interpreter exit)."""
    with _lock:
        items = list(_clients.values())
        _clients.clear()
    for client, _conn in items:
        try:
            client.close()
        except Exception:
            pass


atexit.register(close_all)
