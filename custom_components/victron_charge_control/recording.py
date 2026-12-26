"""Shared passive diagnostics for timed recordings and recent history."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
import math
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING, Literal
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
from .incidents import (
    AUTOMATIC, TIMELINE_LIMIT, Cooldowns, IncidentRules, incident_limit_seconds, needs_history, remember_incident,
)
from .measurements import Measurements
from .recent_history import Ring, frame, preceding, remember
from .recorded_decisions import DecisionRecorder
from .recording_store import (
    INTERVALS, OPTIONS, RETENTION, ProtectedLimitError, RecordingStore, include_history, shift, supported, whole_number,
)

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


@dataclass
class _Occurrence:
    """Keep each triggering observation and its own clocks until the writer starts."""

    faults: list[tuple[str, str]]
    at: float
    now: datetime
    kind: str
    data: dict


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
    "recording_invalid_range": "Select a time within this recording",
    "recording_invalid_settings": "Settings require configure or start",
    "recording_ring_required": "Enable a ring covering the requested prehistory or set history to zero",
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
        self.investigation_lock = asyncio.Lock()
        self.chart_index = None, []
        self.build = None
        self.loaded = False
        self.closed = False
        self._next_progress = 0
        self._signal = f"{DOMAIN}_recording_{entry.entry_id}"
        self.expiry = None
        self.settings = {
            **AUTOMATIC, **RETENTION, "duration_minutes": 60, "profile": "high_detail",
            "ring_enabled": False, "ring_minutes": 15,
        }
        self.ring = None
        self.source = None
        self.rules = None
        self.cooldowns = Cooldowns()
        self.occurrences = deque()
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
        if self.settings["ring_enabled"] or self.settings["automatic_enabled"] or interrupted:
            await self._prepare_capture()
        if self.settings["ring_enabled"] and not self.closed:
            self._enable_ring()
        eligible = (s for s in reversed(self.recordings) if supported(s))
        self.cooldowns.restore(eligible, self.hass.loop.time(), dt_util.utcnow())
        if self.settings["automatic_enabled"] and not self.closed:
            self._arm()
        if interrupted and not self.closed:
            self.cooldowns.restore([interrupted], self.hass.loop.time(), dt_util.utcnow())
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
            if operation == "start" or options.get("ring_enabled") or options.get("automatic_enabled"):
                await self._prepare_capture()
            if card and options:
                if operation not in {"configure", "start"}:
                    raise RecordingError("recording_invalid_settings")
                settings = self.settings | options
                if needs_history(settings):
                    raise RecordingError("recording_ring_required")
                await self._io(self.store.configure, settings)
                self.settings = settings
                if settings["ring_enabled"] and not self.ring:
                    self._enable_ring()
                elif self.ring and settings["ring_enabled"]:
                    self.ring.minutes = settings["ring_minutes"]
                elif self.ring:
                    self._disable_ring()
                if settings["automatic_enabled"] and not self.rules:
                    self._arm()
                elif self.rules and not settings["automatic_enabled"]:
                    self.rules = None
                    if not self.ring and not self.current:
                        self._release_source()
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
        status.pop("incidents", None)
        return status

    async def _start(self, settings: dict, resume: dict | None = None, triggers=()) -> None:
        if triggers:
            first, last = triggers[0][1], triggers[-1][1]
            self.start_time, now = first.at, first.now
            self.duration = settings["after_minutes"] * 60
        else:
            self.start_time, now = self.hass.loop.time(), dt_util.utcnow()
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
        self.history = None
        self.pending: list[dict] = []
        self.gap: dict | None = None
        self.writing = False
        self.checkpoint = resume
        elapsed = 0
        history = self.current.get("history_seconds", 0)
        if resume:
            start = datetime.fromisoformat(resume["started_at"])
            if resume.get("automatic"):
                self.duration = (datetime.fromisoformat(resume["deadline"]) - start).total_seconds()
            else:
                self.duration += history
                self.current["deadline"] = resume.get("manual_deadline", resume["deadline"])
            self.duration = max(self.duration, resume["duration_seconds"])
            remaining = (datetime.fromisoformat(self.current["deadline"]) - now).total_seconds()
            elapsed = min(self.duration, max(resume["duration_seconds"], self.duration - remaining))
            self.start_time -= elapsed
            # Restore the live schedule at the precision of the stored UTC deadline.
            live = round(elapsed - history, 6)
            expected = resume.get("history_expected_samples", 0) + int(live // self.interval)
            missed = expected - resume["expected_samples"]
            self._row("gap", {
                "reason": "restart", "from_seconds": resume["duration_seconds"], "to_seconds": elapsed,
                "dropped_samples": missed, "dropped_events": 0, "unknown_loss": True,
            }, elapsed, now)
            self.current.update(
                unknown_loss=True, expected_samples=expected,
                dropped_samples=resume["dropped_samples"] + missed, duration_seconds=elapsed,
            )
            if elapsed >= self.duration or resume.get("automatic"):
                if resume.get("incidents"):
                    self.current["sampling_seconds"] = resume["duration_seconds"]
                self.current["reason"] = "interrupted"
                if await self._write() and self.current.get("incidents"):
                    self._notify_incident()
                self.current = None
                return
        try:
            self._attach("recording", elapsed, now)
        except RecordingError:
            self.current = None
            raise
        self.timer = self.hass.loop.call_at(self.start_time + history + int(elapsed - history) + 1, self._tick)
        if triggers:
            self.current["automatic"] = True
            previous = None
            for fault, event in triggers:
                if event is not previous:
                    self._row(event.kind, event.data, event.at - self.start_time, event.now)
                    previous = event
                self._incident(fault, event, starting=True)
            if not settings["after_minutes"]:
                # Include the last observation without extending the trigger deadline.
                self.duration = last.at - first.at
                await self._finish("completed")
                return
        if not await self._write():
            raise RecordingError(self.error_code)

    def _attach(self, destination: Literal["recording", "ring", "triggers"], elapsed=0, now=None):
        """Share one passive source. Arming triggers alone needs no stored baseline."""
        first = self.source is None
        try:
            if first:
                self.latest = {}
                self.source = Measurements(self.coordinator, self._change, self._event)
                self.decisions = DecisionRecorder(self.coordinator, self._event)
            baseline = self.source.snapshot()
            if destination == "ring":
                self.ring = Ring(self.hass.loop.time(), self.zone, baseline, self.settings["ring_minutes"], self.latest)
            elif destination == "recording":
                self._row("baseline", baseline, elapsed, now)
                for item in preceding(self.latest):
                    if item.at >= self.start_time + elapsed:
                        continue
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
            if destination == "ring":
                self.ring = None
            self.error_code = "recording_start_failed"
            raise RecordingError(self.error_code) from None

    def _arm(self):
        if not self.source:
            self._attach("triggers")
        self.rules = IncidentRules(self.source.trace.previous_safety, self.coordinator)

    def _incident(self, fault, event, *, starting=False):
        at, now = event.at, event.now
        before = self.settings["before_minutes"] * 60
        after = self.settings["after_minutes"] * 60
        elapsed = max(0, at - self.start_time)
        # Keep sequence time monotonic when other evidence arrived while the worker waited.
        order = elapsed if starting else min(self.duration, self._elapsed())
        # An earlier trigger in this same batch may just have started its cooldown.
        if group := self.cooldowns.group(fault, at):
            marker = {**group[1], "phase": "repeat"}
            self._row("incident", marker, order, now)
            remember_incident(self.current, marker, now)
            return
        start = datetime.fromisoformat(self.current["started_at"])
        automatic = self.current.get("automatic")
        if self.ring and before > elapsed and not self.current.get("incidents") and self.ring.start < self.start_time:
            self.history = self.ring.snapshot(
                self.start_time, start, (before - elapsed) / 60, prefix=True,
            )
        if elapsed + after > self.duration:
            if not automatic:
                self.current.setdefault("manual_deadline", self.current["deadline"])
            self.duration = min(elapsed + after, incident_limit_seconds(self.current))
            if self.duration < elapsed + after:
                self.current["coverage_limited"] = True
            self.current["deadline"] = (start + timedelta(seconds=self.duration)).isoformat(timespec="microseconds")
        data = {
            "version": 1, "incident_id": uuid4().hex, "fault": fault, "phase": "trigger",
            "requested_before_seconds": before, "requested_after_seconds": after,
            "cooldown_seconds": self.cooldowns.duration(fault, at, self.settings["cooldown_minutes"]),
            "before_seconds": min(before, elapsed + (self.history[0]["duration_seconds"] if self.history else 0)),
        }
        self._row("incident", data, order, now)
        remember_incident(self.current, data, now)
        self.cooldowns.add(self.current, data, at)

    async def _capture(self):
        """One bounded worker, independent of the report and control callbacks."""
        while self.occurrences:
            async with self._update():
                batch = [self.occurrences[0]]
                # A verification failure and its resulting safety stop can
                # arrive in the same control tick, even with zero posthistory.
                while len(self.occurrences) > 1:
                    following = self.occurrences[1]
                    if following.at - batch[0].at > .1 or any(
                        phase != "trigger" for _, phase in batch[-1].faults + following.faults
                    ):
                        break
                    batch.append(following)
                    self.occurrences.popleft()
                try:
                    if not self.closed and self.rules:
                        await self._group(batch)
                except RecordingError:
                    # _io has already published the storage error.
                    pass
                finally:
                    self.occurrences.popleft()

    async def _group(self, batch):
        triggers = []
        for occurrence in batch:
            for fault, phase in occurrence.faults:
                if group := self.cooldowns.group(fault, occurrence.at):
                    session_id, event = group
                    marker = {**event, "phase": "repeat" if phase == "trigger" else phase}
                    if self.current and self.current["session_id"] == session_id and not self.current["reason"]:
                        self._event("incident", marker)
                        remember_incident(self.current, marker, occurrence.now)
                    else:
                        await self._follow_up(session_id, marker, occurrence.now)
                elif phase == "trigger":
                    triggers.append((fault, occurrence))
        if not triggers:
            return
        if not self.current:
            await self._start(self.settings, triggers=triggers)
        elif not self.current["reason"]:
            for fault, occurrence in triggers:
                self._incident(fault, occurrence)
            await self._write()

    async def _follow_up(self, session_id, marker, now):
        saved = next((s for s in self.recordings if s["session_id"] == session_id), None)
        if not saved or not supported(saved) or saved.get("timeline_limited"):
            return
        session = saved.copy()
        remember_incident(session, marker, now)
        if session.get("timeline_limited"):
            session["unknown_loss"] = True
            await self._io(self.store.append, session, [])
            return
        previous = session["duration_seconds"]
        elapsed = max(previous, (now - datetime.fromisoformat(session["started_at"])).total_seconds())
        session.setdefault("sampling_seconds", previous)
        session["duration_seconds"] = elapsed
        gap = {
            "reason": "cooldown", "from_seconds": previous, "to_seconds": elapsed,
            "dropped_samples": 0, "dropped_events": 0, "unknown_loss": False,
        }
        rows = []
        for kind, data in [("gap", gap), ("incident", marker)]:
            row = orjson.loads(frame(0, now, self.zone, kind, data).raw)
            rows.append({**row, "sequence": session["total_rows"], "elapsed_seconds": elapsed})
            session["total_rows"] += 1
        await self._io(self.store.append, session, rows)

    def _enable_ring(self):
        self._attach("ring")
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
        if not self.rules and (not self.current or self.current["reason"]):
            self._release_source()

    async def _shutdown(self, _event=None) -> None:
        self.closed = True
        self.rules = None
        if self.ring:
            self._disable_ring()
        if self.expiry:
            self.expiry.cancel()
        if self.current:
            self._end_capture("interrupted")
        if self.source:
            self._release_source()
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
        if data and self.rules:
            faults = [(fault, phase) for fault, phase in self.rules.observe(kind, data, at)
                      if self.settings["trigger_" + fault]]
            if faults and len(self.occurrences) < TIMELINE_LIMIT:
                self.occurrences.append(_Occurrence(faults, at, now, kind, data))
                if len(self.occurrences) == 1:
                    self.hass.async_create_task(self._capture(), eager_start=False)
        if not self.current or self.current["reason"]:
            return data is not None and (self.ring is not None or kind == "settings")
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
        history = self.current.get("history_seconds", 0)
        buffered = self.current.get("history_expected_samples", 0)
        expected = buffered + int((elapsed - history) // self.interval)
        due = expected - self.current["expected_samples"]
        if due <= 0:
            return
        first = history + (self.current["expected_samples"] - buffered + 1) * self.interval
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
        history = self.current.get("history_seconds", 0)
        next_tick = min(self.duration, history + int(elapsed - history) + 1)
        self.timer = self.hass.loop.call_at(self.start_time + next_tick, self._tick)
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
            previous_count = summary["total_rows"]
            self.checkpoint = await self._io(self.store.append, summary, rows, self.history)
            if self.history:
                prefix, _ = self.history
                self.history = None
                duration = prefix["duration_seconds"]
                self.duration += duration
                self.start_time -= duration
                include_history(self.current, prefix)
                added = self.checkpoint["total_rows"] - previous_count
                self.current["total_rows"] += added
                for row in self.pending:
                    shift(row, duration)
                    row["sequence"] += added
                if self.gap:
                    shift({"kind": "gap", "data": self.gap, "elapsed_seconds": 0}, duration)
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
            else:
                self.cooldowns.rejected(self.current["session_id"])
            self.history = None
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
        if not self.ring and not self.rules:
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
        if reason == "stopped":
            for event in self.current.get("incidents", []):
                if event["phase"] != "trigger":
                    continue
                required = datetime.fromisoformat(event["timestamp"]) + timedelta(seconds=event["requested_after_seconds"])
                if required > dt_util.utcnow():
                    self.current["early_stop"] = True
                    self._row("incident", {
                        "phase": "early_stop", "version": 1, "incident_id": event["incident_id"], "fault": event["fault"],
                    }, elapsed, datetime.fromisoformat(self.current["started_at"]) + timedelta(seconds=elapsed))
                    break

    async def _finish(self, reason: str) -> None:
        self._end_capture(reason)
        if await self._write():
            if self.closed and self.current["reason"] == "interrupted":
                self.recordings = [self.current, *self.recordings]
            elif self.current.get("incidents"):
                self._notify_incident()
            self.current = None

    def _notify_incident(self):
        persistent_notification.async_create(
            self.hass, "An incident recording is available in Diagnostics.",
            "Victron Charge Control", f"{DOMAIN}_incident_{uuid4().hex}",
        )
