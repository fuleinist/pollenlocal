"""Thread-safe SQLite key-value cache for upstream HTTP payloads."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_CACHE_PATH = Path(tempfile.gettempdir()) / "pollenlocal_cache.sqlite3"
DEFAULT_TTL_SECONDS = 15 * 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS http_cache (
    cache_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at REAL NOT NULL,
    fetched_iso TEXT NOT NULL
)
"""


def _utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class CacheStore:
    """SQLite-backed JSON cache supporting fresh and stale reads."""

    def __init__(self, db_path: str | Path = DEFAULT_CACHE_PATH) -> None:
        self._path = str(db_path)
        self._lock = threading.Lock()
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    def get(
        self,
        key: str,
        max_age_s: float = DEFAULT_TTL_SECONDS,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Fetch a cached entry if present, annotating staleness and age."""
        now_ts = time.time() if now is None else float(now)
        with self._lock:
            row = self._conn.execute(
                "SELECT payload, fetched_at, fetched_iso FROM http_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        payload_raw, fetched_at, fetched_iso = row
        age_s = max(0.0, now_ts - float(fetched_at))
        return {
            "payload": json.loads(payload_raw),
            "fetchedAt": fetched_iso,
            "fetchedTimestamp": float(fetched_at),
            "ageSeconds": round(age_s, 2),
            "stale": age_s > max_age_s,
        }

    def set(
        self, key: str, payload: Any, now: float | None = None
    ) -> dict[str, Any]:
        """Store a JSON-serializable payload and return its cache metadata."""
        now_ts = time.time() if now is None else float(now)
        iso = _utc_iso(now_ts)
        encoded = json.dumps(payload, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO http_cache (cache_key, payload, fetched_at, fetched_iso)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload = excluded.payload,
                    fetched_at = excluded.fetched_at,
                    fetched_iso = excluded.fetched_iso
                """,
                (key, encoded, now_ts, iso),
            )
            self._conn.commit()
        return {
            "payload": payload,
            "fetchedAt": iso,
            "fetchedTimestamp": now_ts,
            "ageSeconds": 0.0,
            "stale": False,
        }

    def clear(self) -> None:
        """Delete all cached entries."""
        with self._lock:
            self._conn.execute("DELETE FROM http_cache")
            self._conn.commit()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()
