"""Volatile diagnostic evidence. Only an explicit save reaches recording storage."""

from bisect import bisect_left, bisect_right
from collections import deque
from datetime import timedelta
import math
from typing import NamedTuple
from uuid import uuid4

import orjson


MEMORY_LIMIT = 32_000_000
# Conservative allowances beyond payload bytes for the tuple, float, bytes
# header, deque slot and allocator rounding, plus fixed containers and keys.
FRAME_OVERHEAD = 256
FIXED_OVERHEAD = 65_536


class Frame(NamedTuple):
    """Immutable event, shared by a ring and any save already in progress."""

    at: float
    slot: str | None
    raw: bytes

    @property
    def size(self):
        return len(self.raw) + FRAME_OVERHEAD


def frame(at, now, zone, kind, data, note=None):
    row = {
        "kind": kind, "data": data, "timestamp": now.isoformat(timespec="microseconds"),
        "local_offset": now.astimezone(zone).isoformat()[-6:],
    }
    if note:
        row["private_note"] = note
    slot = kind
    if kind == "command":
        slot = data["role"] if data["command_id"] and data["transition"] != "suppressed" else None
    return Frame(at, slot, orjson.dumps(row))


def remember(context, item):
    """A settings edit may follow the last decision before the next dispatch."""
    if item.slot == "decision":
        context["decision_settings"] = context.get("settings")
    if item.slot not in (None, "marker", "incident", "gap", "change", "sample"):
        context[item.slot] = item


def preceding(context):
    return sorted(dict.fromkeys(item for item in context.values() if item), key=lambda item: item.at)


def advance(readings, context, item):
    """Fold expired measurements into the baseline, retaining only effective evidence."""
    if item.slot in ("sample", "change"):
        readings.update({key: orjson.dumps(value) for key, value in orjson.loads(item.raw)["data"].items()})
    else:
        remember(context, item)


class Ring:
    """Hold immutable rows for an independent, non-destructive snapshot."""

    def __init__(self, start, zone, baseline, minutes, latest):
        self.start = start
        self.zone = zone
        self.minutes = minutes
        self.readings = {key: orjson.dumps(value) for key, value in baseline.items()}
        self.context = latest.copy()
        self.latest = latest
        self.rows = deque()
        self.retained_bytes = FIXED_OVERHEAD + self._baseline_size()
        self.memory_start = None

    @property
    def size(self):
        # Include the live context even while some frames are shared.
        return self.retained_bytes + sum(item.size for item in self.latest.values() if item)

    def _baseline_size(self):
        return sum(len(value) + FRAME_OVERHEAD for value in self.readings.values()) + sum(
            item.size for item in self.context.values() if item
        )

    def append(self, item):
        self.rows.append(item)
        self.retained_bytes += item.size
        # Leave routine age eviction to the sampler, outside control callbacks.
        if item.slot == "sample" or self.size > MEMORY_LIMIT:
            self.trim(item.at)

    def trim(self, end):
        self.start = max(self.start, end - self.minutes * 60)
        while self.rows and (self.rows[0].at < self.start or self.size > MEMORY_LIMIT):
            item = self.rows.popleft()
            if item.at >= self.start:
                self.start = self.rows[0].at if self.rows else end
                self.memory_start = self.start
            self.retained_bytes -= item.size
            if item.slot not in (None, "marker", "gap"):
                before = self._baseline_size()
                advance(self.readings, self.context, item)
                self.retained_bytes += self._baseline_size() - before

    def snapshot(self, end, now, minutes, *, prefix=False, include_trigger=False):
        self.trim(end)
        start = max(self.start, end - minutes * 60)
        duration = end - start
        instant = now - timedelta(seconds=duration)
        summary = {
            "session_id": uuid4().hex, "reason": "ring", "profile": "high_detail",
            "started_at": instant.isoformat(timespec="microseconds"),
            "ended_at": now.isoformat(timespec="microseconds"), "duration_seconds": duration,
            "lookback_minutes": minutes, "truncated": duration < minutes * 60,
            "size_bytes": 0, "total_rows": 0, "samples": 0, "expected_samples": 0,
            "dropped_samples": 0, "dropped_events": 0, "unknown_loss": False,
        }
        rows = tuple(self.rows)
        if prefix:
            # The live capture already owns everything from its start onward.
            # For automatic starts the triggering frame itself belongs here.
            boundary = bisect_right if include_trigger else bisect_left
            rows = rows[:boundary(rows, end, key=lambda row: row.at)]
        return summary, _rows(
            summary, start, instant, self.zone, self.readings.copy(), self.context.copy(), rows
        )


def _window(start, instant, zone, readings, context, rows):
    """Resolve a shorter lookback without changing the live buffer."""
    index = 0
    while index < len(rows) and rows[index].at < start:
        advance(readings, context, rows[index])
        index += 1
    baseline = {key: orjson.loads(value) for key, value in readings.items()}
    yield frame(start, instant, zone, "baseline", baseline)
    yield from preceding(context)
    while index < len(rows):
        yield rows[index]
        index += 1


def _rows(summary, start, *window):
    """Expand a snapshot one row at a time in the recording writer."""
    for at, _, raw in _window(start, *window):
        row = orjson.loads(raw)
        if at < start:
            row["context"] = True
        row.update(sequence=summary["total_rows"], elapsed_seconds=round(max(0, at - start), 6))
        if row["kind"] == "sample":
            summary["samples"] += 1
            summary["expected_samples"] += 1
        if row["kind"] == "gap":
            gap = row["data"]
            if gap["to_seconds"] < start:
                continue
            if gap["from_seconds"] < start:
                omitted = math.ceil(start - gap["from_seconds"])
                gap["from_seconds"] += omitted
                gap["dropped_samples"] -= omitted
            gap["from_seconds"] -= start
            gap["to_seconds"] -= start
            summary["expected_samples"] += gap["dropped_samples"]
            summary["dropped_samples"] += gap["dropped_samples"]
            summary["dropped_events"] += gap["dropped_events"]
        summary["total_rows"] += 1
        yield row
