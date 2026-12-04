"""
Long-Term Memory (LTM) backed by SQLite.

SQLite gives atomic writes (a crash mid-write cannot corrupt earlier entries) and
locking for access from several worker processes. Keys are hashed so very
long task descriptions stay cheap to index.
"""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional


class LTMStore:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS memory ("
                " key_hash TEXT PRIMARY KEY,"
                " key TEXT NOT NULL,"
                " value TEXT NOT NULL,"
                " updated_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open, commit (or roll back) and always close, so no file handle lingers."""
        conn = sqlite3.connect(self.db_path, timeout=10)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _hash(key: str) -> str:
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Optional[Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM memory WHERE key_hash = ?", (self._hash(key),)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key: str, value: Any) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO memory (key_hash, key, value) VALUES (?, ?, ?)"
                " ON CONFLICT(key_hash) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
                (self._hash(key), key, json.dumps(value)),
            )

    def clear(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM memory")

    def __len__(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM memory").fetchone()[0]
