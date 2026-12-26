"""Read-only investigation of completed captures, using the report's filtered rows."""

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
import sqlite3
import zlib

from .recording import RecordingError
from .recording_export import Archive
from .recording_store import supported

BUCKETS = 128
COMMAND_LIMIT = 100
GAPS_PER_BUCKET = 4


def hide_private_note(row):
    """WebSocket clients fetch note text separately over authenticated HTTP."""
    if row.pop("private_note", None):
        row["has_note"] = True


def _scheduled(decision):
    demand = decision.get("demand") or {}
    if demand.get("mode") in ("manual", "auto"):
        return next((slot for slot in ("charge", "pv_charge", "discharge") if demand.get(slot)), "idle")
    return None


def _values(row):
    kind, data = row["kind"], row["data"]
    if kind in ("baseline", "sample", "change"):
        for role in (
            "grid_power", "battery_power", "solar_surplus", "soc", "min_soc", "max_soc", "minimum_soc",
            "active_limit", "mode", "desired_action", "target_setpoint", "buy_price", "sell_price", "ram",
        ):
            if role in data:
                item = data[role]
                yield "observed" if role == "ram" else role, item["value"] if item["state"] == "valid" else None
    elif kind == "settings":
        yield "plan", data["values"].get("active_fixed_plan")
    elif kind == "decision":
        yield "target_setpoint", data.get("target_setpoint_w")
        yield "dispatch", data.get("dispatch")
        yield "scheduled", _scheduled(data)
        yield "desired_action", data.get("desired_action")
    elif kind == "command" and data["role"] == "ram":
        if data["transition"] == "sent":
            yield "sent", data.get("effective")


class _Bucket:
    """Retain endpoints and both extrema, with a line break for every intervening outage."""

    def __init__(self):
        self.first = self.last = self.low = self.high = self.gap = None

    def add(self, seq, stamp, value):
        if value is None:
            self.gap = (seq, stamp)
        point = seq, stamp, value, self.gap
        self.first = self.first or point
        self.last = point
        if value is not None:
            if not self.low or value < self.low[2]:
                self.low = point
            if not self.high or value > self.high[2]:
                self.high = point

    def points(self):
        previous = -1
        for seq, stamp, value, gap in sorted({self.first, self.last, self.low, self.high} - {None}):
            if gap and previous < gap[0] < seq:
                yield [gap[1], None]
            yield [stamp, value]
            previous = seq


def _marker(row):
    kind, data = row["kind"], row["data"]
    if kind == "marker":
        return "note" if row.get("has_note") else "marker"
    if kind == "gap":
        return "gap"
    if kind == "safety":
        if data.get("latched") or data.get("conflicts") or data.get("conflict") or not data.get("connected"):
            return "fault"
        return "change"
    if kind == "incident":
        return "fault" if data.get("phase") in ("trigger", "repeat") else "change"
    if kind == "command" and data["transition"] in ("failed", "timeout", "mismatch"):
        return "fault"
    if (kind == "settings" and data.get("changes")) or (kind == "change" and ("mode" in data or "desired_action" in data)):
        return "change"
    return None


@dataclass
class _Span:
    """Sparse seek hints for the last chart. No readings or private notes retained."""

    first: int
    stamp: str
    last: int
    low: str = ""
    high: str = ""


def _seed_states(archive, buckets):
    # Only state bands carry forward into a zoom, never measurements.
    settings = (archive.settings or {}).get("values", {})
    prior = archive.before.get("decision", {}).get("data", {})
    for role, value in (
        ("mode", settings.get("control_mode")), ("plan", settings.get("active_fixed_plan")),
        ("desired_action", prior.get("desired_action")), ("dispatch", prior.get("dispatch")),
        ("scheduled", _scheduled(prior)),
    ):
        if value is not None and role not in buckets:
            buckets[role][0].add(-1, archive.start.isoformat(timespec="microseconds"), value)


def _chart(archive, spans):
    # At most 2048 hints, even for an entire day. Command outcomes can
    # precede or follow a decision, so keep the range of linked IDs per span.
    stride = max(64, archive.session["total_rows"] // 2048 + 1)
    buckets = defaultdict(lambda: defaultdict(_Bucket))
    markers = {}
    gap_counts = defaultdict(int)
    findings = archive.analysis
    width = max((archive.end - archive.start).total_seconds(), 1e-6) / BUCKETS

    def bucket(at):
        seconds = (at - archive.start).total_seconds()
        return min(BUCKETS - 1, max(0, int(seconds / width)))

    seeded = False
    for row in archive.rows():
        hide_private_note(row)
        findings.observe(row)
        seq, stamp = row["sequence"], row["timestamp"]
        # A saved ring carries its preceding context after the baseline.
        if not seeded and row["kind"] != "baseline":
            seeded = True
            _seed_states(archive, buckets)
        if not spans or seq - spans[-1].first >= stride:
            spans.append(_Span(seq, stamp, seq))
        span = spans[-1]
        span.last = seq
        if row["kind"] == "command" and (ref := row["data"].get("decision_id")):
            span.low, span.high = min(span.low or ref, ref), max(span.high, ref)
        index = bucket(datetime.fromisoformat(stamp))
        # Other command transitions can repeat an old cached observation.
        data = row["data"]
        if row["kind"] == "command" and data["role"] == "ram" and data["transition"] == "readback":
            observed = data.get("observed") or {}
            if received := observed.get("received_at"):
                at = datetime.fromisoformat(received)
                if archive.start <= at <= archive.end:
                    value = observed["value"] if observed["state"] == "valid" else None
                    buckets["observed"][bucket(at)].add(seq, received, value)
        for role, value in _values(row):
            buckets[role][index].add(seq, stamp, value)
        if kind := _marker(row):
            slot = 0
            if kind == "gap":
                gap_counts[index] += 1
                slot = min(gap_counts[index], GAPS_PER_BUCKET)
            marker = markers.setdefault((index, kind, slot), {
                "timestamp": stamp, "sequence": seq, "count": 0, "kind": kind,
            })
            marker["count"] += 1
            if kind == "gap":
                low = archive.origin + timedelta(seconds=row["data"]["from_seconds"])
                high = archive.origin + timedelta(seconds=row["data"]["to_seconds"])
                start = max(low, archive.start).isoformat(timespec="microseconds")
                marker.setdefault("gap_start", start)
                # Keep the first exact interval separate from the extent of
                # any overflow group. Never shade the good samples between gaps.
                key = "gap_end" if marker["count"] == 1 else "group_end"
                marker[key] = high.isoformat(timespec="microseconds")
                for bins in buckets.values():
                    bins[index].add(seq, start, None)
    if not seeded:
        _seed_states(archive, buckets)
    return {
        "start": archive.start.isoformat(timespec="microseconds"),
        "end": archive.end.isoformat(timespec="microseconds"),
        "time_zone": archive.session.get("environment", {}).get("time_zone"),
        "severity": dict(findings.severity), "findings": findings.findings,
        "series": {role: [p for bucket in bins.values() for p in bucket.points()] for role, bins in buckets.items()},
        "markers": list(markers.values()),
    }


async def investigate(recorder, fields, *, point):
    """Use a snapshot of the completed catalog after loading it on first access."""
    await recorder.execute("status", {})
    session = next((s for s in recorder.recordings if s["session_id"] == fields["session_id"]), None)
    if not session or not supported(session):
        raise RecordingError("recording_not_found")
    archive = Archive(recorder.store, session, {**fields, "context_seconds": 0, "include_notes": True})
    by_time = point and "sequence" not in fields
    if archive.start > archive.end or (by_time and (
        "at" not in fields or not archive.start <= fields["at"] <= archive.end
    )):
        raise RecordingError("recording_invalid_range")
    # Serialize investigations independently of the recorder's writer.
    key = session["session_id"], session["total_rows"], archive.start, archive.end
    try:
        async with recorder.investigation_lock:
            if point:
                cached, spans = recorder.chart_index
                return await recorder.hass.async_add_executor_job(_point, archive, fields, spans if cached == key else [])
            spans = []
            result = await recorder.hass.async_add_executor_job(_chart, archive, spans)
            recorder.chart_index = key, spans
            return result
    except (OSError, sqlite3.Error, zlib.error, KeyError, ValueError, TypeError, OverflowError):
        raise RecordingError("recording_storage_unavailable") from None


def _commands(archive, spans, ref):
    # Recheck exact references after seeking, or stream directly after a
    # reconnect if another card has replaced the sparse index.
    for span in spans or [_Span(0, "", archive.session["total_rows"] - 1, ref, ref)]:
        if span.low <= ref <= span.high:
            for row in archive.rows("command", span.first, span.last):
                if not row["context"] and row["data"].get("decision_id") == ref:
                    yield row


def _locate(archive, fields, spans):
    by_sequence = "sequence" in fields
    key = "sequence" if by_sequence else "timestamp"
    cursor = fields[key] if by_sequence else fields["at"].isoformat(timespec="microseconds")
    previous = selected = following = None
    offset = 0
    for index, span in enumerate(spans):
        if (span.first if by_sequence else span.stamp) > cursor:
            break
        offset = span.first
        previous = spans[index - 1].last if index else None
    for row in archive.rows(offset=offset, through=spans[-1].last if spans else None):
        if row[key] > cursor:
            following = row["sequence"]
            break
        if selected:
            previous = selected["sequence"]
        selected = row
    if by_sequence and (not selected or selected["sequence"] != cursor):
        raise RecordingError("recording_invalid_range")
    return previous, selected, following


def _point(archive, fields, spans):
    previous, selected, following = _locate(archive, fields, spans)
    decision = archive.before.get("decision")
    commands = []
    truncated = False
    if selected:
        hide_private_note(selected)
        page = archive.store.page(archive.session["session_id"], selected["sequence"], 1)
        decision = page.get("preceding_decision")
        if selected["kind"] == "decision":
            decision = selected
        elif selected["kind"] == "command":
            commands = [selected]
            decision = page.get("linked_decisions", {}).get(selected["data"].get("decision_id"))
    if decision and datetime.fromisoformat(decision["timestamp"]) > archive.end:
        decision = None
    settings = None
    if decision:
        decision = archive.linked_evidence(decision)
        if revision := decision["data"].get("revision"):
            if linked := archive.store.reference(archive.session, revision, decision["sequence"]):
                settings = archive.linked_evidence(linked)
        if ref := decision["data"].get("decision_id"):
            # Bound a long-lived dispatch to the latest transitions, keeping
            # the selected command visible even if it is older.
            latest = deque(_commands(archive, spans, ref), maxlen=COMMAND_LIMIT + 1)
            truncated = len(latest) > COMMAND_LIMIT
            recent = list(latest)[-COMMAND_LIMIT:]
            commands = [selected, *recent[1:]] if commands and selected not in recent else recent
    return {
        "row": selected, "previous": previous, "next": following,
        "decision": decision, "settings": settings, "commands": commands, "commands_truncated": truncated,
    }
