"""Private, incremental diagnostic records. All methods run in the HA executor."""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import zlib


class RecordingStore:
    """Commit a batch and its catalog checkpoint in one transaction."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _write(self):
        self.path.parent.mkdir(mode=0o700, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, value TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, summary TEXT)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS evidence "
                "(id TEXT, sequence INTEGER, payload BLOB, PRIMARY KEY(id, sequence)) WITHOUT ROWID"
            )
            yield db

    def load(self) -> tuple[dict, list[dict]]:
        if not self.path.exists():
            return {}, []
        with closing(sqlite3.connect(self.path)) as db:
            settings = db.execute("SELECT value FROM settings WHERE id = 1").fetchone()
            recordings = []
            for (value,) in db.execute("SELECT summary FROM sessions ORDER BY rowid DESC"):
                session = json.loads(value)
                if session["reason"] is None:
                    session.update(reason="interrupted", unknown_loss=True)
                recordings.append(session)
            return json.loads(settings[0]) if settings else {}, recordings

    def configure(self, settings: dict) -> None:
        with self._write() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (1, ?)", (json.dumps(settings),))

    def append(self, summary: dict, rows: list[dict]) -> dict:
        session_id = summary["session_id"]
        with self._write() as db:
            for row in rows:
                payload = zlib.compress(json.dumps(row, allow_nan=False).encode(), 1)
                db.execute("INSERT INTO evidence VALUES (?, ?, ?)", (session_id, row["sequence"], payload))
                summary["size_bytes"] += len(payload)
            db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?)", (session_id, json.dumps(summary)))
        return summary

    def page(self, session_id: str, offset: int, limit: int) -> dict:
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(
                "SELECT payload FROM evidence WHERE id = ? AND sequence >= ? ORDER BY sequence LIMIT ?",
                (session_id, offset, limit + 1),
            ).fetchall()
        return {
            "rows": [json.loads(zlib.decompress(payload)) for (payload,) in rows[:limit]],
            "next_offset": offset + limit if len(rows) > limit else None,
        }
