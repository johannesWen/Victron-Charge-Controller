"""Private, incremental diagnostic records. All methods run in the HA executor."""

from contextlib import closing, contextmanager, suppress
from datetime import datetime, timedelta
from itertools import chain
import json
from pathlib import Path
import shutil
import sqlite3
import zlib

import voluptuous as vol

from homeassistant.util import dt as dt_util

from .incidents import AUTOMATIC, TIMELINE_LIMIT, TRIGGERS, needs_history

INTERVALS = {"high_detail": 1, "standard": 5, "long_term": 30}
RETENTION = {"retention_days": 7, "storage_limit_mb": 500, "recording_limit": 20}
# Leave headroom for the rollback journal, the next bounded batch and HA itself.
RESERVE = 128_000_000
# Leave room for an in-flight batch before enforcing the 2 GB maximum on commit.
MAX_BYTES = 2_000_000_000 + RESERVE
BLOCK_BYTES = 1_048_576


def whole_number(value):
    if type(value) is not int:
        raise vol.Invalid("Expected a whole number")
    return value


OPTIONS = {
    vol.Optional("duration_minutes"): vol.All(whole_number, vol.Range(min=15, max=1440)),
    vol.Optional("profile"): vol.All(str, vol.In(INTERVALS)),
}
SETTINGS = {
    **OPTIONS,
    vol.Optional("automatic_enabled"): bool,
    vol.Optional("before_minutes"): vol.All(whole_number, vol.Range(min=0, max=60)),
    vol.Optional("after_minutes"): vol.All(whole_number, vol.Range(min=0, max=30)),
    vol.Optional("cooldown_minutes"): vol.All(whole_number, vol.Range(min=1, max=1440)),
    **{vol.Optional(key): bool for key in TRIGGERS},
    vol.Optional("ring_enabled"): bool,
    vol.Optional("ring_minutes"): vol.All(whole_number, vol.In([5, 15, 30, 60])),
    vol.Optional("retention_days"): vol.All(whole_number, vol.Range(min=1, max=30)),
    vol.Optional("storage_limit_mb"): vol.All(whole_number, vol.Range(min=100, max=2000)),
    vol.Optional("recording_limit"): vol.All(whole_number, vol.Range(min=1, max=100)),
}
_VALIDATORS = {str(name): vol.Schema(rule) for name, rule in SETTINGS.items()}


def blocks(rows):
    """Bound each compressed block even for large plan and settings revisions."""
    block, encoded, size = [], [], 2
    for row in rows:
        raw = json.dumps(row, allow_nan=False, separators=(",", ":")).encode()
        if len(raw) + 2 > BLOCK_BYTES:
            raise ValueError
        if len(block) == 32 or size + len(raw) > BLOCK_BYTES:
            yield block, zlib.compress(b"[" + b",".join(encoded) + b"]", 3)
            block, encoded, size = [], [], 2
        encoded.append(raw)
        block.append(row)
        size += len(raw) + 1
    if block:
        yield block, zlib.compress(b"[" + b",".join(encoded) + b"]", 3)


def decode(payload):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(payload, BLOCK_BYTES)
    if not decoder.eof:
        raise ValueError
    return json.loads(raw)


def counter(value):
    return type(value) is int and value >= 0


def supported(session):
    version = session.get("recording_format", 0)
    return type(version) is int and version in (0, 1)


def valid_checkpoint(session):
    """Check catalog metadata before scheduling expiry or resuming a timed session."""
    try:
        start = datetime.fromisoformat(session["started_at"])
        duration = session["duration_seconds"]
        maximum = 86400
        if "incidents" in session:
            events = session["incidents"]
            if not (isinstance(events, list) and 0 < len(events) <= TIMELINE_LIMIT
                    and events[0]["phase"] == "trigger" and all(
                        datetime.fromisoformat(event["timestamp"]).tzinfo is not None
                        and "trigger_" + event["fault"] in TRIGGERS
                        and type(event["incident_id"]) is str
                        and event["phase"] in ("trigger", "repeat", "recovered")
                        and type(event["cooldown_seconds"]) in (int, float)
                        and 0 < event["cooldown_seconds"] <= 86400
                        and 0 <= event["requested_after_seconds"] <= 1800 for event in events
                    )):
                return False
            maximum += 3600 + 1800 + 86400  # Ring, extension, then follow-up events.
        if not (
            start.tzinfo is not None and type(duration) in (int, float) and 0 <= duration <= maximum
            and type(session["unknown_loss"]) is bool
            and all(counter(session[key]) for key in (
                "expected_samples", "samples", "dropped_samples", "dropped_events", "size_bytes",
            ))
            and session["expected_samples"] == session["samples"] + session["dropped_samples"]
        ):
            return False
        if session["reason"] is not None:
            return True
        minutes = session["duration_minutes"]
        if session.get("incidents"):
            history = session.get("history_seconds", 0)
            limit = 3600 if session.get("automatic") else minutes * 60 + 1800
            if not session.get("automatic"):
                original = datetime.fromisoformat(session.get("manual_deadline", session["deadline"]))
                if original != start + timedelta(seconds=history, minutes=minutes):
                    return False
            return (
                session["total_rows"] > 0 and type(minutes) is int and 15 <= minutes <= 1440
                and 0 <= history <= 3600 and session["profile"] in INTERVALS
                and counter(session.get("history_expected_samples", 0))
                and session.get("history_expected_samples", 0) <= session["expected_samples"]
                and duration <= limit + history
                and start <= datetime.fromisoformat(session["deadline"]) <= start + timedelta(seconds=limit + history)
            )
        return (
            session["total_rows"] > 0 and type(minutes) is int and 15 <= minutes <= 1440
            and duration <= minutes * 60 and session["profile"] in INTERVALS
            and datetime.fromisoformat(session["deadline"]) == start + timedelta(minutes=minutes)
        )
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def expires_at(session, days):
    return datetime.fromisoformat(session["started_at"]) + timedelta(days=days, seconds=session["duration_seconds"])


class ProtectedLimitError(Exception):
    """Protected recordings leave insufficient room for the requested operation."""


class RecordingStore:
    """Commit a compressed batch and its catalog checkpoint in one transaction."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.size = 0
        self.recordings: list[dict] = []
        self.next_expiry: datetime | None = None

    def _catalog(self, sessions, days):
        self.recordings = [{"protected": False, **item} for item in sessions if item["reason"] is not None]
        self.next_expiry = min(
            (expires_at(item, days) for item in self.recordings if not item["protected"]),
            default=None,
        )

    def _check_path(self) -> None:
        private = self.path.parent
        if private.is_symlink() or self.path.is_symlink() or private.stat().st_mode & 0o077:
            raise OSError("Unsafe recording location")

    @contextmanager
    def _write(self, writing_id=None):
        self.path.parent.mkdir(mode=0o700, exist_ok=True)
        self._check_path()
        free = shutil.disk_usage(self.path.parent).free
        if free < RESERVE:
            raise OverflowError
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            # Return freed pages to the host on commit. Older installations
            # require a one-time rebuild, including room for the temporary copy.
            db.execute("PRAGMA auto_vacuum=FULL")
            if not db.execute("PRAGMA auto_vacuum").fetchone()[0]:
                if free < RESERVE + 2 * self.size:
                    raise OverflowError
                db.execute("VACUUM")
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
            db.execute("CREATE INDEX IF NOT EXISTS context_evidence ON context_blocks(id, last_row)")
            yield db
            sessions, days = self._cleanup(db, writing_id, page_size)
        self.size = self.path.stat().st_size
        self._catalog(reversed(sessions), days)

    def _cleanup(self, db, writing_id, page_size):
        """Apply age first, then count and occupied pages, in the same transaction."""
        settings = self._settings(db)
        now = dt_util.utcnow()
        sessions = [json.loads(value) for value, in db.execute("SELECT summary FROM sessions ORDER BY rowid")]
        eligible = [
            item for item in sessions if item["reason"] is not None
            and not item.get("protected") and item["session_id"] != writing_id
        ]
        for item in eligible:
            if expires_at(item, settings["retention_days"]) <= now:
                self._delete(db, item["session_id"])
                sessions.remove(item)
        limit = settings["storage_limit_mb"] * 1_000_000

        def over_limit():
            used = db.execute("PRAGMA page_count").fetchone()[0] - db.execute("PRAGMA freelist_count").fetchone()[0]
            return len(sessions) > settings["recording_limit"] or used * page_size > limit

        for item in eligible:
            if not over_limit():
                break
            if item in sessions:
                self._delete(db, item["session_id"])
                sessions.remove(item)
        if over_limit():
            if any(item.get("protected") for item in sessions):
                raise ProtectedLimitError
            raise OverflowError
        return sessions, settings["retention_days"]

    def _settings(self, db):
        result = db.execute("SELECT value FROM settings WHERE id = 1").fetchone()
        stored = json.loads(result[0]) if result else {}
        settings = RETENTION.copy()
        if isinstance(stored, dict):
            for name, validate in _VALIDATORS.items():
                if name in stored:
                    with suppress(vol.Invalid):
                        settings[name] = validate(stored[name])
        # Do not silently extend an opted-in history window after damage.
        if "ring_minutes" not in settings:
            settings.pop("ring_enabled", None)
        if not AUTOMATIC.keys() <= settings.keys() or needs_history(settings):
            settings.pop("automatic_enabled", None)
        return settings

    def _delete(self, db, session_id):
        # A large deletion can journal the old pages and move the tail of
        # the file. The previous database size bounds that temporary work.
        if self.size > RESERVE and shutil.disk_usage(self.path.parent).free < self.size + RESERVE:
            raise OverflowError
        db.execute("DELETE FROM evidence WHERE id = ?", (session_id,))
        db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def manage(self, action: str, summary: dict) -> None:
        with self._write() as db:
            session_id = summary["session_id"]
            if action == "delete":
                self._delete(db, session_id)
            else:
                value = json.dumps(summary | {"protected": action == "protect"})
                db.execute("UPDATE sessions SET summary = ? WHERE id = ?", (value, session_id))

    def _recover(self, db, session_id, session):
        """Check continuity one block at a time, including completed recordings."""
        total = session.get("total_rows")
        intact = counter(total) and session.get("session_id") == session_id and "reason" in session
        if not intact:
            total = db.execute(
                "SELECT COALESCE(MAX(last_row) + 1, 0) FROM evidence WHERE id=?", (session_id,)
            ).fetchone()[0]
        query = "SELECT last_row, payload FROM evidence WHERE id = ? AND last_row < ? ORDER BY last_row"
        count = samples = size = 0
        start = None
        elapsed = 0
        for last, payload in db.execute(query, (session_id, total)):
            try:
                block = decode(payload)
                if last + 1 != count + len(block) or any(
                    row["sequence"] != count + i for i, row in enumerate(block)
                ):
                    break
                if not count:
                    start = block[0]["timestamp"]
                size += len(payload)
                elapsed = block[-1]["elapsed_seconds"]
                samples += sum(row["kind"] == "sample" for row in block)
                count += len(block)
            except (zlib.error, ValueError, KeyError, IndexError, TypeError):
                break
        if not intact or count != total or samples != session.get("samples") or not valid_checkpoint(session):
            expected = session.get("expected_samples")
            expected = max(samples, expected) if counter(expected) else samples
            session.update(
                reason="interrupted", unknown_loss=True, total_rows=count, duration_seconds=elapsed,
                session_id=session_id, started_at=start or session["started_at"], size_bytes=size,
                samples=samples, expected_samples=expected, dropped_samples=expected - samples,
                dropped_events=session.get("dropped_events", 0),
            )
            # Keep damaged metadata out of the scheduler and incident timeline.
            session.pop("incidents", None)
            # Preserve the original bytes. Page requests can only see the valid prefix.
            db.execute("UPDATE sessions SET summary = ? WHERE id = ?", (json.dumps(session), session_id))

    def interrupt(self, checkpoint):
        """Durable fallback before finalization or after a failed append."""
        self._check_path()
        summary = checkpoint | {"reason": "interrupted", "unknown_loss": True}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE sessions SET summary = ? WHERE id = ?", (json.dumps(summary), summary["session_id"]))

    def load(self) -> tuple[dict, dict | None]:
        if not self.path.exists():
            return {}, None
        self._check_path()
        self.size = self.path.stat().st_size
        with closing(sqlite3.connect(self.path)) as db, db:
            settings = self._settings(db)
            sessions = []
            for session_id, value in db.execute("SELECT id, summary FROM sessions ORDER BY rowid DESC").fetchall():
                item = json.loads(value)
                if not isinstance(item, dict):
                    raise ValueError
                # A downgrade must never reinterpret or rewrite unknown evidence.
                if supported(item):
                    self._recover(db, session_id, item)
                elif item.get("reason") is None:
                    item["reason"] = "interrupted"
                sessions.append(item)
            self._catalog(sessions, settings["retention_days"])
            return settings, next((item for item in sessions if item["reason"] is None), None)

    def cleanup(self) -> None:
        with self._write():
            pass

    def configure(self, settings: dict) -> None:
        with self._write() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (1, ?)", (json.dumps(settings),))

    def _prepend(self, db, summary, rows, history):
        """Rebase only the overlapping live window, one compressed block at a time."""
        session_id = summary["session_id"]
        # Move aside inside this transaction. Rollback restores the original
        # prefix and its indexes if the new history exceeds the storage quota.
        db.execute("DELETE FROM context_blocks WHERE id = ?", (session_id,))
        db.execute("UPDATE evidence SET id = 'overlap' WHERE id = ?", (session_id,))
        history_summary, prefix = history
        yield from prefix
        cursor = db.execute("SELECT payload FROM evidence WHERE id = 'overlap' ORDER BY last_row")
        existing = (row for payload, in cursor for row in decode(payload))
        count = history_summary["total_rows"]
        for row in chain(existing, rows):
            if row["kind"] == "baseline" or row.get("context"):
                continue
            shift(row, history_summary["duration_seconds"])
            row["sequence"] = count
            count += 1
            yield row
        db.execute("DELETE FROM evidence WHERE id = 'overlap'")
        summary["total_rows"] = count
        include_history(summary, history_summary)

    def append(self, summary: dict, rows: list[dict], history=None) -> dict:
        session_id = summary["session_id"]
        with self._write(session_id) as db:
            if history:
                summary["size_bytes"] = 0
                rows = self._prepend(db, summary, rows, history)
            for block, payload in blocks(rows):
                db.execute("INSERT INTO evidence VALUES (?, ?, ?)", (session_id, block[-1]["sequence"], payload))
                index_context(db, session_id, block)
                summary["size_bytes"] += len(payload)
            if "sampling_seconds" in summary:
                # A cooldown event never moves an older capture to the top.
                db.execute("UPDATE sessions SET summary = ? WHERE id = ?", (json.dumps(summary), session_id))
            else:
                db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?)", (session_id, json.dumps(summary)))
        return summary

    def reference(self, session, ref, before):
        """Resolve a single prior decision or revision without a long read transaction."""
        self._check_path()
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='context_blocks'").fetchone():
                if block := context_block(db, session["session_id"], ref, before, session["total_rows"]):
                    first, payload = block
                    return next(row for row in decode(payload) if row["sequence"] == first)
        return None

    def original_summary(self, session):
        self._check_path()
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(
                "SELECT CAST(summary AS BLOB) FROM sessions WHERE id=?", (session["session_id"],),
            ).fetchone()[0]

    def payloads(self, session):
        """Read a completed recording in short transactions, releasing writers between blocks."""
        self._check_path()
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            offset = 0
            while offset < session["total_rows"]:
                blocks = db.execute(
                    "SELECT last_row, payload FROM evidence WHERE id=? AND last_row>=? AND last_row<? "
                    "ORDER BY last_row LIMIT 4", (session["session_id"], offset, session["total_rows"]),
                ).fetchall()
                if not blocks:
                    raise ValueError
                for last, payload in blocks:
                    offset = last + 1
                    yield last, payload

    def page(self, session_id: str, offset: int, limit: int) -> dict:
        self._check_path()
        rows = []
        with closing(sqlite3.connect(self.path)) as db:
            summary = db.execute("SELECT summary FROM sessions WHERE id = ?", (session_id,)).fetchone()
            total = json.loads(summary[0])["total_rows"]
            for (payload,) in db.execute(
                "SELECT payload FROM evidence WHERE id = ? AND last_row >= ? AND last_row < ? ORDER BY last_row LIMIT ?",
                (session_id, offset, total, limit + 1),
            ):
                rows.extend(row for row in decode(payload) if row["sequence"] >= offset)
                if len(rows) > limit:
                    break
            result = {"rows": rows[:limit], "next_offset": offset + limit if len(rows) > limit else None}
            if rows and db.execute("SELECT 1 FROM sqlite_master WHERE name='context_blocks'").fetchone():
                result.update(page_context(db, session_id, offset, result["rows"], total))
            return result


def shift(row, seconds):
    row["elapsed_seconds"] = round(row["elapsed_seconds"] + seconds, 6)
    if row["kind"] == "gap":
        for key in ("from_seconds", "to_seconds"):
            row["data"][key] += seconds


def include_history(session, history):
    session.update(
        started_at=history["started_at"], history_seconds=history["duration_seconds"],
        history_samples=history["samples"], history_expected_samples=history["expected_samples"],
    )
    for key in ("duration_seconds", "samples", "expected_samples", "dropped_samples", "dropped_events"):
        session[key] += history[key]


def index_context(db, session_id, block):
    """Index exact references and the first decision per block for time-based seeks."""
    references = {}
    for row in block:
        if row["kind"] == "decision":
            references.setdefault("decision", row["sequence"])
            references[row["data"]["decision_id"]] = row["sequence"]
        elif row["kind"] == "settings":
            references[row["data"]["revision"]] = row["sequence"]
    if references:
        db.executemany("INSERT INTO context_blocks VALUES (?, ?, ?, ?)", (
            (session_id, ref, first, block[-1]["sequence"]) for ref, first in references.items()
        ))


def context_block(db, session_id, reference, before, total, first_context=False):
    return db.execute(
        "SELECT first_row, payload FROM context_blocks JOIN evidence USING (id, last_row) "
        "WHERE id=? AND reference=? AND first_row<? AND last_row<? ORDER BY first_row "
        + ("ASC" if first_context else "DESC") + " LIMIT 1",
        (session_id, reference, before, total),
    ).fetchone()


def page_context(db, session_id, offset, rows, total):
    """Resolve prior and command-linked decisions within the intact recording."""
    def lookup(reference, before=total, *, first_context=False):
        if block := context_block(db, session_id, reference, before, total, first_context):
            first, payload = block
            block_rows = decode(payload)
            if first_context:
                row = next((item for item in block_rows if item["sequence"] == first), {})
                return row if row.get("context") else None
            for row in reversed(block_rows):
                if reference == "decision":
                    if row["sequence"] < before and row["kind"] == "decision":
                        return row
                elif row["sequence"] == first:
                    return row
        return None

    # A saved lookback or overlapping recording stores prior context directly
    # after its baseline. Never promote a later, in-window decision.
    decision = lookup("decision", first_context=True) if offset == 0 else lookup("decision", offset)
    # Synchronous writes can precede their decision row. Confirmations may
    # arrive after another dispatch. Only the recorded ID links the two.
    requested = {row["data"]["decision_id"] for row in rows if row["kind"] == "command"}
    local = {row["data"]["decision_id"] for row in rows if row["kind"] == "decision"}
    linked = {ref: match for ref in requested - local if ref and (match := lookup(ref))}
    revisions = {}
    available = {row["data"]["revision"] for row in rows if row["kind"] == "settings"}
    for row in [decision, *rows, *linked.values()]:
        if row and row["kind"] == "decision" and (ref := row["data"].get("revision")) and ref not in available:
            available.add(ref)
            if revision := lookup(ref, row["sequence"]):
                revisions[ref] = revision["data"]
    return {"preceding_decision": decision, "linked_decisions": linked, "revisions": revisions}
