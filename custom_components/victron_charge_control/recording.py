"""Shared passive diagnostics for timed recordings and recent history."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
import math
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING
from uuid import uuid4
from zoneinfo import ZoneInfo
import zlib

import orjson
import voluptuous as vol

from homeassistant.components import persistent_notification
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, __version__
from homeassistant.core import ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .diagnostics import _build, gx_identity
from .measurements import Measurements
from .recent_history import Ring, frame, preceding, remember
from .recorded_decisions import DecisionRecorder
from .recording_store import INTERVALS, OPTIONS, RETENTION, ProtectedLimitError, RecordingStore, supported, whole_number

if TYPE_CHECKING:
    from .coordinator import VictronChargeControlCoordinator

MAX_PENDING = 128
ENTITY_PROGRESS_SECONDS = 30
ACTIONS = {
    "start_recording": "start", "stop_recording": "stop", "recording_status": "status",
    "mark_event": "mark", "save_ring_buffer": "save",
}


LOOKBACK = vol.All(whole_number, vol.Range(min=1, max=60))
COMMENT = vol.All(str, vol.Length(max=500))


@dataclass(repr=False)
class _PrivateNote:
    """Hide note text in HA service call representations."""

    text: str


def _marker_fields(data):
    # HA publishes the original service data on call_service and logs invalid
    # inputs. Extract the private field before validation and event dispatch.
    values = data.copy()
    data.pop("comment", None)
    return vol.Schema({vol.Optional("comment"): vol.All(COMMENT, vol.Coerce(_PrivateNote))})(values)


ERROR_MESSAGES = {
    "recording_insufficient_space": "Insufficient recording space",
    "recording_storage_unavailable": "Recording storage unavailable",
    "recording_shutting_down": "Controller is shutting down",
    "recording_confirm_delete": "Confirm deletion of this recording",
    "recording_not_found": "Recording not found",
    "recording_already_running": "A recording is already running",
    "recording_protected_limit": "Protected recordings prevent cleanup. Unprotect a recording or raise the limits.",
    "recording_invalid_settings": "Settings require configure or start",
    "ring_empty": "The ring buffer is empty",
    "marker_inactive": "No active recording or enabled ring buffer",
    "recording_inactive": "No active recording",
    "recording_start_failed": "Could not start recording",
}


class RecordingError(ServiceValidationError):
    """Expose a stable reason to the card and a readable message to HA actions."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(ERROR_MESSAGES[code])


class Recorder:
    """Serialize actions while keeping control callbacks independent of disk I/O."""

    def __init__(self, coordinator: VictronChargeControlCoordinator) -> None:
        self.coordinator = coordinator
        self.hass = coordinator.hass
        entry = coordinator.config_entry
        self.store = RecordingStore(Path(self.hass.config.path(
            f".{DOMAIN}", f"{sha256(entry.entry_id.encode()).hexdigest()[:16]}.sqlite"
        )))
        self.lock = asyncio.Lock()
        self.build = None
        self.loaded = False
        self.closed = False
        self._next_progress = 0
        self._signal = f"{DOMAIN}_recording_{entry.entry_id}"
        self.expiry = None
        self.settings = {
            **RETENTION, "duration_minutes": 60, "profile": "high_detail",
            "ring_enabled": False, "ring_minutes": 15,
        }
        self.ring = None
        self.source = None
        self.zone = ZoneInfo(self.hass.config.time_zone)
        self.recordings: list[dict] = []
        self.current: dict | None = None
        self.error_code: str | None = None
        for service, operation in ACTIONS.items():
            async_register_admin_service(
                self.hass, DOMAIN, service, self._service,
                vol.Schema({
                    "start": OPTIONS, "mark": _marker_fields, "save": {vol.Optional("lookback_minutes"): LOOKBACK},
                }.get(operation, {})),
                supports_response=SupportsResponse.OPTIONAL,
            )
        entry.async_on_unload(self.close)

    @asynccontextmanager
    async def _update(self, *, progress: bool = False):
        """Publish the resulting state even when a write fails."""
        async with self.lock:
            count = len(self.recordings)
            error = self.error_code
            try:
                yield
            finally:
                if not progress or error != self.error_code or count != len(self.recordings):
                    self._notify_entities()

    def _notify_entities(self) -> None:
        self._next_progress = self.hass.loop.time() + ENTITY_PROGRESS_SECONDS
        async_dispatcher_send(self.hass, self._signal, self._metrics())

    async def close(self) -> None:
        """Save the current recording on unload."""
        for service in ACTIONS:
            self.hass.services.async_remove(DOMAIN, service)
        await self._shutdown()

    async def _service(self, call: ServiceCall) -> dict:
        # HA also considers the owner an admin while the account is inactive.
        if call.context.user_id:
            user = await self.hass.auth.async_get_user(call.context.user_id)
            if not user or not user.is_active:
                raise Unauthorized(context=call.context)
        options = dict(call.data)
        if "comment" in options:
            options["comment"] = options["comment"].text
        return await self.execute(ACTIONS[call.service], options)

    async def _io(self, operation, *args):
        try:
            previous = self.store.recordings
            result = await self.hass.async_add_executor_job(operation, *args)
            if previous is not self.store.recordings:
                self.recordings = self.store.recordings
                if self.loaded:
                    self._schedule_cleanup()
                    self.error_code = None
            return result
        except ProtectedLimitError:
            self.error_code = "recording_protected_limit"
        except OverflowError:
            self.error_code = "recording_insufficient_space"
        except (OSError, sqlite3.Error, zlib.error, KeyError, ValueError, TypeError):
            self.error_code = "recording_storage_unavailable"
        persistent_notification.async_create(
            self.hass, ERROR_MESSAGES[self.error_code], "Victron Charge Control recording", f"{DOMAIN}_recording"
        )
        raise RecordingError(self.error_code)

    async def _prepare_capture(self):
        if self.build is None:
            self.build = await self.hass.async_add_executor_job(_build)
        self.environment = {
            **self.build, **gx_identity(self.coordinator.config_entry.runtime_data),
            "home_assistant": __version__, "time_zone": self.zone.key,
        }

    async def async_load(self) -> None:
        stored, interrupted = await self._io(self.store.load)
        self.settings.update(stored)
        self.error_code = None
        self.loaded = True
        if self.store.next_expiry and self.store.next_expiry <= dt_util.utcnow():
            with suppress(RecordingError):
                await self._io(self.store.cleanup)
        self._schedule_cleanup()
        if self.settings["ring_enabled"] or interrupted:
            await self._prepare_capture()
        if self.settings["ring_enabled"] and not self.closed:
            self._enable_ring()
        if interrupted and not self.closed:
            await self._start(interrupted, resume=interrupted)

    def _schedule_cleanup(self) -> None:
        """Wake only when the earliest unprotected recording expires."""
        if self.expiry:
            self.expiry.cancel()
        deadline = self.store.next_expiry
        if deadline and not self.closed:
            delay = max(1, (deadline - dt_util.utcnow()).total_seconds())
            self.expiry = self.hass.loop.call_later(delay, lambda: self.hass.async_create_task(self._expire()))

    async def _expire(self) -> None:
        async with self._update():
            if not self.closed:
                with suppress(RecordingError):
                    await self._io(self.store.cleanup)

    async def execute(self, operation: str, options: dict, *, card: bool = False) -> dict:
        if operation == "status" and self.loaded and not options:
            # Progress and losses must remain visible even if an executor write stalls.
            return self._status(card)
        # Timestamp markers immediately, even during a slow write or save.
        if operation == "mark" and options.keys() <= {"comment"} and not self.closed:
            if not self._event("marker", {}, note=options.get("comment")):
                raise RecordingError("marker_inactive")
            return self._status(card)
        # A previous batch may still hold the lock. Stop observing immediately.
        if operation == "stop" and not options and self.current and not self.closed:
            self._end_capture("stopped")
        async with self._update(progress=operation == "details"):
            if self.closed:
                raise RecordingError("recording_shutting_down")
            if not self.loaded:
                try:
                    await self.async_load()
                except ServiceValidationError:
                    if operation != "status":
                        raise
            if operation in {"details", "protect", "unprotect", "delete"}:
                summary = next((s for s in self.recordings if s["session_id"] == options["session_id"]), None)
                if not summary or operation == "details" and not supported(summary):
                    raise RecordingError("recording_not_found")
                if operation != "details":
                    if operation == "delete" and options.get("confirm") is not True:
                        raise RecordingError("recording_confirm_delete")
                    await self._io(self.store.manage, operation, summary)
                    return self._status(card)
                return await self._io(
                    self.store.page, options["session_id"], options["offset"], options["limit"]
                )
            if operation == "save" and options.keys() <= {"lookback_minutes"}:
                if not self.ring:
                    raise RecordingError("ring_empty")
                summary, rows = self.ring.snapshot(
                    self.hass.loop.time(), dt_util.utcnow(), options.get("lookback_minutes", self.settings["ring_minutes"])
                )
                summary.update(recording_format=1, environment=self.environment)
                await self._io(self.store.append, summary, rows)
                return self._status(True) if card else {k: v for k, v in summary.items() if k != "environment"}
            if "comment" in options or "lookback_minutes" in options:
                raise RecordingError("recording_invalid_settings")
            if operation == "start" and self.current:
                raise RecordingError("recording_already_running")
            if operation == "start" or options.get("ring_enabled"):
                await self._prepare_capture()
            if card and options:
                if operation not in {"configure", "start"}:
                    raise RecordingError("recording_invalid_settings")
                settings = self.settings | options
                await self._io(self.store.configure, settings)
                self.settings = settings
                if settings["ring_enabled"] and not self.ring:
                    self._enable_ring()
                elif self.ring and settings["ring_enabled"]:
                    self.ring.minutes = settings["ring_minutes"]
                elif self.ring:
                    self._disable_ring()
            if operation == "start":
                await self._start(self.settings | options)
            elif operation == "stop":
                if not self.current:
                    raise RecordingError("recording_inactive")
                await self._finish("stopped")
            return self._status(card)

    def _elapsed(self) -> float:
        return self.hass.loop.time() - self.start_time

    def _metrics(self) -> dict:
        """Share only operational fields with diagnostics and recording status."""
        latest = self.recordings[0] if self.recordings else {}
        collecting = self.current and not self.current["reason"]
        return {
            "recorder_available": self.loaded and not self.closed,
            "active": bool(self.current),
            "ring_active": self.ring is not None,
            "remaining_seconds": max(0, math.ceil(self.duration - self._elapsed())) if collecting else 0,
            "recording_count": len(self.recordings),
            "storage_bytes": self.store.size,
            "last_recording": latest.get("started_at"),
            "dropped_samples": (self.current or latest).get("dropped_samples", 0),
            "last_error_code": self.error_code,
        }

    def _status(self, card: bool) -> dict:
        session = self.current or (self.recordings[0] if self.recordings else {})
        collecting = self.current and not session["reason"]
        elapsed = self._elapsed() if collecting else session.get("duration_seconds", 0)
        end = self.hass.loop.time()
        if self.ring:
            self.ring.trim(end)
        status = {
            **self.settings,
            "session_id": None, "started_at": None, "deadline": None,
            "samples": 0, "expected_samples": 0, "dropped_samples": 0,
            "dropped_events": 0, "unknown_loss": False, "size_bytes": 0,
            **session,
            **self._metrics(),
            "ring_coverage_seconds": end - self.ring.start if self.ring else 0,
            "ring_bytes": self.ring.size if self.ring else 0,
            "ring_memory_limited": bool(self.ring and self.ring.memory_start == self.ring.start),
            "ring_started_at": (
                dt_util.utcnow() - timedelta(seconds=end - self.ring.start)
            ).isoformat(timespec="microseconds") if self.ring else None,
            "elapsed_seconds": elapsed,
            "last_error": ERROR_MESSAGES.get(self.error_code),
        }
        status.pop("environment", None)
        if card:
            catalog = [{k: v for k, v in row.items() if k != "environment"} for row in self.recordings]
            return {"settings": self.settings, "status": status, "recordings": catalog}
        return status

    async def _start(self, settings: dict, resume: dict | None = None) -> None:
        now = dt_util.utcnow()
        self.start_time = self.hass.loop.time()
        self.duration = settings["duration_minutes"] * 60
        self.interval = INTERVALS[settings["profile"]]
        self.error_code = None
        self.current = resume.copy() if resume else {
            "profile": settings["profile"], "duration_minutes": settings["duration_minutes"],
            "session_id": uuid4().hex, "recording_format": 1, "environment": self.environment,
            "started_at": now.isoformat(timespec="microseconds"),
            "deadline": (now + timedelta(seconds=self.duration)).isoformat(timespec="microseconds"),
            "reason": None, "duration_seconds": 0, "size_bytes": 0, "total_rows": 0,
            "samples": 0, "expected_samples": 0, "dropped_samples": 0,
            "dropped_events": 0, "unknown_loss": False,
        }
        self.pending: list[dict] = []
        self.gap: dict | None = None
        self.writing = False
        self.checkpoint = resume
        elapsed = 0
        if resume:
            remaining = (datetime.fromisoformat(resume["deadline"]) - now).total_seconds()
            elapsed = min(self.duration, max(resume["duration_seconds"], self.duration - remaining))
            self.start_time -= elapsed
            expected = int(elapsed // self.interval)
            missed = expected - resume["expected_samples"]
            self._row("gap", {
                "reason": "restart", "from_seconds": resume["duration_seconds"], "to_seconds": elapsed,
                "dropped_samples": missed, "dropped_events": 0, "unknown_loss": True,
            }, elapsed, now)
            self.current.update(
                unknown_loss=True, expected_samples=expected,
                dropped_samples=resume["dropped_samples"] + missed, duration_seconds=elapsed,
            )
            if elapsed >= self.duration:
                self.current["reason"] = "interrupted"
                await self._write()
                self.current = None
                return
        try:
            self._attach(False, elapsed, now)
        except RecordingError:
            self.current = None
            raise
        self.timer = self.hass.loop.call_at(self.start_time + int(elapsed) + 1, self._tick)
        if not await self._write():
            raise RecordingError(self.error_code)

    def _attach(self, ring, elapsed, now):
        """One passive source feeds both destinations."""
        first = self.source is None
        try:
            if first:
                self.latest = {}
                self.source = Measurements(self.coordinator, self._change, self._event)
                self.decisions = DecisionRecorder(self.coordinator, self._event)
            baseline = self.source.snapshot()
            if ring:
                self.ring = Ring(self.hass.loop.time(), self.zone, baseline, self.settings["ring_minutes"], self.latest)
            else:
                self._row("baseline", baseline, elapsed, now)
                for item in preceding(self.latest):
                    self.pending.append({
                        **orjson.loads(item.raw), "sequence": self.current["total_rows"],
                        "elapsed_seconds": elapsed, "context": True,
                    })
                    self.current["total_rows"] += 1
            if first:
                self.decisions.start()
                self.source.start()
                self.unsubscribe = self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._shutdown)
        except Exception:
            if first and self.source:
                self.decisions.stop()
                self.source.stop()
                self.source = None
            if ring:
                self.ring = None
            self.error_code = "recording_start_failed"
            raise RecordingError(self.error_code) from None

    def _enable_ring(self):
        self._attach(True, 0, dt_util.utcnow())
        self.next_sample = self.ring.start + 1
        self.ring_timer = self.hass.loop.call_at(self.next_sample, self._ring_tick)

    def _ring_tick(self):
        at, now = self.hass.loop.time(), dt_util.utcnow()
        due = max(1, int(at - self.next_sample) + 1)
        data = None
        with suppress(Exception):
            data = self.source.snapshot()
        missed = due - int(data is not None)
        if missed:
            self.ring.append(frame(at, now, self.zone, "gap", {
                "from_seconds": self.next_sample, "to_seconds": self.next_sample + missed - 1,
                "dropped_samples": missed, "dropped_events": 0, "unknown_loss": False,
            }))
        if data is not None:
            self.ring.append(frame(at, now, self.zone, "sample", data))
        self.next_sample += due
        self.ring_timer = self.hass.loop.call_at(self.next_sample, self._ring_tick)

    def _disable_ring(self):
        self.ring_timer.cancel()
        self.ring = None
        if not self.current or self.current["reason"]:
            self._release_source()

    async def _shutdown(self, _event=None) -> None:
        self.closed = True
        if self.ring:
            self._disable_ring()
        if self.expiry:
            self.expiry.cancel()
        if self.current:
            self._end_capture("interrupted")
        async with self._update():
            if self.current:
                await self._finish("interrupted")

    def _row(self, kind, data, elapsed, now, note=None) -> None:
        self.pending.append({
            "sequence": self.current["total_rows"], "kind": kind, "data": data,
            "timestamp": now.isoformat(timespec="microseconds"),
            "elapsed_seconds": round(elapsed, 6), "local_offset": now.astimezone(self.zone).isoformat()[-6:],
        })
        if note:
            self.pending[-1]["private_note"] = note
        self.current["total_rows"] += 1

    def _loss(self, key: str, count: int, start: float, end: float) -> None:
        if not self.gap:
            self.gap = {
                "dropped_samples": 0, "dropped_events": 0, "unknown_loss": False,
                "from_seconds": start, "to_seconds": end,
            }
        self.gap["from_seconds"] = min(self.gap["from_seconds"], start)
        self.gap["to_seconds"] = max(self.gap["to_seconds"], end)
        self.gap[key] += count
        self.current[key] += count

    def _flush_gap(self, elapsed: float) -> None:
        if self.gap:
            self._row("gap", self.gap, elapsed, dt_util.utcnow())
            self.gap = None

    def _change(self, data: dict | None) -> None:
        self._event("change", data)

    def _event(self, kind: str, data: dict | None, *, note=None) -> bool:
        """Never wait for the writer or create a task per input report."""
        now = dt_util.utcnow()
        at = self.hass.loop.time()
        if data is None and self.ring:
            self.ring.append(frame(at, now, self.zone, "gap", {
                "from_seconds": at, "to_seconds": at,
                "dropped_samples": 0, "dropped_events": 1, "unknown_loss": False,
            }))
        elif data is not None and (self.ring or kind in ("settings", "safety", "command", "decision")):
            item = frame(at, now, self.zone, kind, data, note)
            remember(self.latest, item)
            if self.ring:
                self.ring.append(item)
        if not self.current or self.current["reason"]:
            return self.ring is not None and data is not None
        elapsed = self._elapsed()
        if elapsed >= self.duration:
            return self.ring is not None
        if data is None or len(self.pending) >= MAX_PENDING:
            self._loss("dropped_events", 1, elapsed, elapsed)
            return kind == "marker" and self.ring is not None
        self._flush_gap(elapsed)
        self._row(kind, data, elapsed, now, note)
        if len(self.pending) >= MAX_PENDING // 2:
            self._schedule_write()
        return True

    def _sample(self, elapsed: float) -> None:
        """Account for each due interval once. Do not backfill missed observations."""
        expected = int(elapsed // self.interval)
        due = expected - self.current["expected_samples"]
        if due <= 0:
            return
        first = (self.current["expected_samples"] + 1) * self.interval
        self.current["expected_samples"] = expected
        data = None
        # Allow one scheduler tick of jitter, independent of the sampling profile.
        if len(self.pending) < MAX_PENDING and self._elapsed() < self.duration + 1:
            try:
                data = self.source.snapshot()
            except Exception:
                # A failed observation is a gap, never a controller failure.
                pass
        missed = due - int(data is not None)
        if missed:
            self._loss("dropped_samples", missed, first, first + (missed - 1) * self.interval)
        if data is not None:
            self._flush_gap(elapsed)
            self._row("sample", data, elapsed, dt_util.utcnow())
            self.current["samples"] += 1

    def _tick(self) -> None:
        """Align timers to the monotonic start, independent of writer latency."""
        elapsed = self._elapsed()
        if elapsed >= self.duration:
            self._end_capture("completed")
            self.hass.async_create_task(self._complete(self.current))
            return
        dropped = self.current["dropped_samples"]
        self._sample(elapsed)
        # Keep progress visible even when the writer stalls. Signal losses promptly.
        if self.hass.loop.time() >= self._next_progress or self.current["dropped_samples"] != dropped:
            self._notify_entities()
        self.timer = self.hass.loop.call_at(self.start_time + int(elapsed) + 1, self._tick)
        if self.pending or self.gap:
            self._schedule_write()

    def _schedule_write(self) -> None:
        if not self.writing:
            self.writing = True
            self.hass.async_create_task(self._flush(self.current))

    async def _flush(self, session: dict) -> None:
        async with self._update(progress=True):
            if self.current is session and not session["reason"]:
                await self._write()
                self.writing = False

    async def _write(self) -> bool:
        if not self.current["reason"]:
            elapsed = min(self.duration, self._elapsed())
            self._flush_gap(elapsed)
            self.current["duration_seconds"] = elapsed
        rows, self.pending = self.pending, []
        try:
            summary = self.current.copy()
            if self.closed and summary["reason"] == "interrupted":
                # Normal HA shutdown checkpoints the timer without completing it.
                summary["reason"] = None
            if summary["reason"] and self.checkpoint:
                await self._io(self.store.interrupt, self.checkpoint)
            self.checkpoint = await self._io(self.store.append, summary, rows)
        except ServiceValidationError:
            if not self.current["reason"]:
                self._detach()
            if self.checkpoint:
                partial = self.checkpoint
                partial.update(
                    reason="error", unknown_loss=True,
                    expected_samples=self.current["expected_samples"],
                    dropped_samples=self.current["expected_samples"] - partial["samples"],
                    dropped_events=self.current["dropped_events"] + sum(
                        row["kind"] not in ("baseline", "sample", "gap") for row in rows + self.pending
                    ),
                )
                # Even under quota pressure the small catalog checkpoint may fit.
                with suppress(RecordingError):
                    await self._io(self.store.interrupt, partial)
                self.recordings = [partial, *self.recordings]
            self.pending.clear()
            self.current = None
            return False
        self.current["size_bytes"] = self.checkpoint["size_bytes"]
        return True

    async def _complete(self, session: dict) -> None:
        async with self._update():
            if self.current is session:
                await self._finish("completed")

    def _detach(self) -> None:
        self.timer.cancel()
        if not self.ring:
            self._release_source()

    def _release_source(self):
        self.unsubscribe()
        self.decisions.stop()
        self.source.stop()
        self.source = None
        self.latest.clear()

    def _end_capture(self, reason: str) -> None:
        if self.current["reason"]:
            return
        elapsed = min(self.duration, self._elapsed())
        self._sample(elapsed)
        self._detach()
        self._flush_gap(elapsed)
        self.current["duration_seconds"] = elapsed
        self.current["reason"] = "completed" if elapsed >= self.duration else reason
        self._notify_entities()

    async def _finish(self, reason: str) -> None:
        self._end_capture(reason)
        if await self._write():
            if self.closed and self.current["reason"] == "interrupted":
                self.recordings = [self.current, *self.recordings]
            self.current = None
