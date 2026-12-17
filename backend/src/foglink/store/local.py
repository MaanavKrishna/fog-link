"""SQLite store under backend/.local/ for running on a laptop."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    namespace TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    expires_at REAL,
    PRIMARY KEY (namespace, key)
)
"""


class SqliteStore:
    name = "local-sqlite"

    def __init__(self, path: Path | str, clock: Any = time.time) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute(_SCHEMA)
        self._lock = threading.Lock()
        self._clock = clock

    def _expiry(self, ttl_seconds: int | None) -> float | None:
        return self._clock() + ttl_seconds if ttl_seconds is not None else None

    def get(self, namespace: str, key: str) -> Any | None:
        with self._lock:
            row = self._db.execute(
                "SELECT value, expires_at FROM kv WHERE namespace = ? AND key = ?", (namespace, key)
            ).fetchone()
        if row is None or (row[1] is not None and row[1] <= self._clock()):
            return None
        return json.loads(row[0])

    def put(self, namespace: str, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO kv (namespace, key, value, expires_at) VALUES (?, ?, ?, ?)",
                (namespace, key, json.dumps(value), self._expiry(ttl_seconds)),
            )

    def delete(self, namespace: str, key: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM kv WHERE namespace = ? AND key = ?", (namespace, key))

    def incr(self, namespace: str, key: str, amount: int, ttl_seconds: int | None = None) -> int:
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT value, expires_at FROM kv WHERE namespace = ? AND key = ?", (namespace, key)
            ).fetchone()
            current = 0
            expires = self._expiry(ttl_seconds)
            if row is not None and (row[1] is None or row[1] > self._clock()):
                current, expires = int(json.loads(row[0])), row[1]
            total = current + amount
            self._db.execute(
                "INSERT OR REPLACE INTO kv (namespace, key, value, expires_at) VALUES (?, ?, ?, ?)",
                (namespace, key, json.dumps(total), expires),
            )
        return total
