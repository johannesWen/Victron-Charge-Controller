"""Private, incremental diagnostic records. All methods run in the HA executor."""

from contextlib import closing, contextmanager
from itertools import batched
import json
from pathlib import Path
import shutil
import sqlite3
import zlib

MAX_RECORDINGS = 20
MAX_BYTES = 500_000_000
# Leave headroom for the rollback journal, the next bounded batch and HA itself.
RESERVE = 128_000_000
BLOCK_BYTES = 1_048_576


class RecordingStore:
    """Commit a compressed batch and its catalog checkpoint in one transaction."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.size = 0

    def _check_path(self) -> None:
        private = self.path.parent
        if private.is_symlink() or self.path.is_symlink() or private.stat().st_mode & 0o077:
            raise OSError("Unsafe recording location")

    @contextmanager
    def _write(self):
        self.path.parent.mkdir(mode=0o700, exist_ok=True)
        self._check_path()
        if shutil.disk_usage(self.path.parent).free < RESERVE or self.size >= MAX_BYTES:
            raise OverflowError
        with closing(sqlite3.connect(self.path)) as db, db:
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
            db.execute(f"PRAGMA max_page_count={MAX_BYTES // page_size}")
            db.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, value TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, summary TEXT)")
            # Index the final sequence of each block for direct seeks, even on a full day.
            db.execute(
                "CREATE TABLE IF NOT EXISTS evidence "
                "(id TEXT, last_row INTEGER, payload BLOB, PRIMARY KEY(id, last_row))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS context_blocks "
                "(id TEXT, reference TEXT, first_row INTEGER, last_row INTEGER, "
                "PRIMARY KEY(id, reference, first_row), "
                "FOREIGN KEY(id, last_row) REFERENCES evidence(id, last_row) ON DELETE CASCADE)"
            )
            yield db
            self.size = db.execute("PRAGMA page_count").fetchone()[0] * page_size

    def load(self) -> tuple[dict, list[dict]]:
        if not self.path.exists():
            return {}, []
        self._check_path()
        self.size = self.path.stat().st_size
        with closing(sqlite3.connect(self.path)) as db:
            settings = db.execute("SELECT value FROM settings WHERE id = 1").fetchone()
            recordings = []
            for (value,) in db.execute("SELECT summary FROM sessions ORDER BY rowid DESC LIMIT ?", (MAX_RECORDINGS,)):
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
            for block in batched(rows, 32):
                raw = json.dumps(block, allow_nan=False, separators=(",", ":")).encode()
                if len(raw) > BLOCK_BYTES:
                    raise ValueError
                payload = zlib.compress(raw, 3)
                db.execute("INSERT INTO evidence VALUES (?, ?, ?)", (session_id, block[-1]["sequence"], payload))
                index_context(db, session_id, block)
                summary["size_bytes"] += len(payload)
            db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?)", (session_id, json.dumps(summary)))
        return summary

    def page(self, session_id: str, offset: int, limit: int) -> dict:
        self._check_path()
        rows = []
        with closing(sqlite3.connect(self.path)) as db:
            for (payload,) in db.execute(
                "SELECT payload FROM evidence WHERE id = ? AND last_row >= ? ORDER BY last_row LIMIT ?",
                (session_id, offset, limit + 1),
            ):
                rows.extend(row for row in decode_block(payload) if row["sequence"] >= offset)
                if len(rows) > limit:
                    break
            result = {"rows": rows[:limit], "next_offset": offset + limit if len(rows) > limit else None}
            if offset and rows and db.execute("SELECT 1 FROM sqlite_master WHERE name='context_blocks'").fetchone():
                result.update(page_context(db, session_id, offset, result["rows"]))
            return result


def decode_block(payload):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(payload, BLOCK_BYTES)
    if not decoder.eof:
        raise ValueError
    return json.loads(raw)


def index_context(db, session_id, block):
    """Index each revision and just the first decision of each compressed block."""
    references = {}
    for row in block:
        if row["kind"] == "decision":
            references.setdefault("decision", row["sequence"])
        elif row["kind"] == "settings":
            references[row["data"]["revision"]] = row["sequence"]
    if references:
        db.executemany("INSERT INTO context_blocks VALUES (?, ?, ?, ?)", (
            (session_id, ref, first, block[-1]["sequence"]) for ref, first in references.items()
        ))


def page_context(db, session_id, offset, rows):
    """Resolve the last known decision and its settings without scanning earlier pages."""
    def preceding(reference, kind):
        block = db.execute(
            "SELECT payload FROM context_blocks JOIN evidence USING (id, last_row) "
            "WHERE id=? AND reference=? AND first_row<? ORDER BY first_row DESC LIMIT 1",
            (session_id, reference, offset),
        ).fetchone()
        if block:
            for row in reversed(decode_block(block[0])):
                if row["sequence"] < offset and row["kind"] == kind and (
                    kind == "decision" or row["data"]["revision"] == reference
                ):
                    return row
        return None

    decision = preceding("decision", "decision")
    revisions = {}
    available = {row["data"]["revision"] for row in rows if row["kind"] == "settings"}
    for row in [decision, *rows]:
        if row and row["kind"] == "decision" and (ref := row["data"].get("revision")) and ref not in available:
            available.add(ref)
            if revision := preceding(ref, "settings"):
                revisions[ref] = revision["data"]
    return {"preceding_decision": decision, "revisions": revisions}
