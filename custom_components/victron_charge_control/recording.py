"""One opt-in manual recording per controller, independent of dashboard clients."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import math
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .recording_store import RecordingStore

if TYPE_CHECKING:
    from .coordinator import VictronChargeControlCoordinator

MAX_PENDING = 128
INTERVALS = {"high_detail": 1, "standard": 5, "long_term": 30}
OPTIONS = {
    vol.Optional("duration_minutes"): vol.All(int, vol.Range(min=15, max=1440)),
    vol.Optional("profile"): vol.All(str, vol.In(INTERVALS)),
}
ACTIONS = {"start_recording": "start", "stop_recording": "stop", "recording_status": "status"}


class Recorder:
    """Serialize actions while keeping control callbacks independent of disk I/O."""

    def __init__(self, coordinator: VictronChargeControlCoordinator) -> None:
        self.coordinator = coordinator
        self.hass = coordinator.hass
        entry = coordinator.config_entry
        self.store = RecordingStore(Path(self.hass.config.path(
            f".{DOMAIN}", f"{entry.entry_id}.sqlite"
        )))
        self.lock = asyncio.Lock()
        self.loaded = False
        self.settings = {"duration_minutes": 60, "profile": "high_detail"}
        self.recordings: list[dict] = []
        self.current: dict | None = None
        self.error: str | None = None
        for service, operation in ACTIONS.items():
            async_register_admin_service(
                self.hass, DOMAIN, service, self._service,
                vol.Schema(OPTIONS if operation == "start" else {}),
                supports_response=SupportsResponse.OPTIONAL,
            )
        entry.async_on_unload(self.close)

    async def close(self) -> None:
        """Save the current recording on unload."""
        for service in ACTIONS:
            self.hass.services.async_remove(DOMAIN, service)
        async with self.lock:
            if self.current:
                await self._finish("interrupted")

    async def _service(self, call: ServiceCall) -> dict:
        # HA also considers the owner an admin while the account is inactive.
        if call.context.user_id:
            user = await self.hass.auth.async_get_user(call.context.user_id)
            if not user or not user.is_active:
                raise Unauthorized(context=call.context)
        return await self.execute(ACTIONS[call.service], dict(call.data))

    async def execute(self, operation: str, options: dict, *, card: bool = False) -> dict:
        async with self.lock:
            if not self.loaded:
                stored, self.recordings = await self.hass.async_add_executor_job(self.store.load)
                self.settings.update(stored)
                self.loaded = True
            if operation == "details":
                if not any(item["session_id"] == options["session_id"] for item in self.recordings):
                    raise ServiceValidationError("Recording not found")
                return await self.hass.async_add_executor_job(
                    self.store.page, options["session_id"], options["offset"], options["limit"]
                )
            if operation == "start" and self.current:
                raise ServiceValidationError("A recording is already running")
            if card and options:
                if operation not in {"configure", "start"}:
                    raise ServiceValidationError("Settings require configure or start")
                settings = self.settings | options
                await self.hass.async_add_executor_job(self.store.configure, settings)
                self.settings = settings
            if operation == "start":
                await self._start(self.settings | options)
            elif operation == "stop":
                if not self.current:
                    raise ServiceValidationError("No active recording")
                await self._finish("stopped")
            if card:
                return {"settings": self.settings, "status": self._status(), "recordings": self.recordings}
            return self._status()

    def _elapsed(self) -> float:
        return self.hass.loop.time() - self.start_time

    def _status(self) -> dict:
        session = self.current or (self.recordings[0] if self.recordings else {})
        elapsed = self._elapsed() if self.current else session.get("duration_seconds", 0)
        return {
            **self.settings,
            "session_id": None, "started_at": None, "deadline": None,
            "samples": 0, "expected_samples": 0, "dropped_samples": 0,
            "dropped_events": 0, "unknown_loss": False, "size_bytes": 0,
            **session,
            "active": bool(self.current),
            "elapsed_seconds": elapsed,
            "remaining_seconds": max(0, math.ceil(self.duration - elapsed)) if self.current else 0,
            "recording_count": len(self.recordings),
            "storage_bytes": sum(item["size_bytes"] for item in self.recordings)
                             + (self.current["size_bytes"] if self.current else 0),
            "last_error": self.error,
        }

    async def _start(self, settings: dict) -> None:
        from .measurements import Measurements

        now = dt_util.utcnow()
        self.start_time = self.hass.loop.time()
        self.duration = settings["duration_minutes"] * 60
        self.interval = INTERVALS[settings["profile"]]
        self.zone = ZoneInfo(self.hass.config.time_zone)
        self.source = Measurements(self.coordinator, self._change)
        baseline = self.source.snapshot()
        self.current = {
            **settings, "session_id": uuid4().hex,
            "started_at": now.isoformat(timespec="microseconds"),
            "deadline": (now + timedelta(seconds=self.duration)).isoformat(timespec="microseconds"),
            "reason": None, "duration_seconds": 0, "size_bytes": 0, "total_rows": 0,
            "samples": 0, "expected_samples": 0, "dropped_samples": 0,
            "dropped_events": 0, "unknown_loss": False,
        }
        self.pending: list[dict] = []
        self.gap: dict | None = None
        self.writing = False
        self._row("baseline", baseline, 0, now)
        self.source.start()
        self.unsubscribe = self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._shutdown)
        self.timer = self.hass.loop.call_at(self.start_time + 1, self._tick)
        await self._write()

    async def _shutdown(self, _event) -> None:
        async with self.lock:
            if self.current:
                await self._finish("interrupted")

    def _row(self, kind, data, elapsed, now) -> None:
        self.pending.append({
            "sequence": self.current["total_rows"], "kind": kind, "data": data,
            "timestamp": now.isoformat(timespec="microseconds"),
            "elapsed_seconds": elapsed, "local_offset": now.astimezone(self.zone).isoformat()[-6:],
        })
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
        """Never wait for the writer or create a task per input report."""
        elapsed = self._elapsed()
        if elapsed >= self.duration:
            return
        if data is None or len(self.pending) >= MAX_PENDING:
            self._loss("dropped_events", 1, elapsed, elapsed)
            return
        self._flush_gap(elapsed)
        self._row("change", data, elapsed, dt_util.utcnow())
        if len(self.pending) >= MAX_PENDING // 2:
            self._schedule_write()

    def _sample(self, elapsed: float) -> None:
        """Account for each due interval once. Do not backfill missed observations."""
        expected = int(elapsed // self.interval)
        due = expected - self.current["expected_samples"]
        if due <= 0:
            return
        first = (self.current["expected_samples"] + 1) * self.interval
        self.current["expected_samples"] = expected
        data = None
        if len(self.pending) < MAX_PENDING and self._elapsed() < self.duration + self.interval:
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
        elapsed = min(self._elapsed(), self.duration)
        self._sample(elapsed)
        if elapsed >= self.duration:
            self.hass.async_create_task(self._complete(self.current))
            return
        self.timer = self.hass.loop.call_at(self.start_time + int(elapsed) + 1, self._tick)
        if self.pending or self.gap:
            self._schedule_write()

    def _schedule_write(self) -> None:
        if not self.writing:
            self.writing = True
            self.hass.async_create_task(self._flush(self.current))

    async def _flush(self, session: dict) -> None:
        async with self.lock:
            if self.current is session:
                await self._write()
                self.writing = False

    async def _write(self) -> None:
        elapsed = min(self.duration, self._elapsed())
        self._flush_gap(elapsed)
        self.current["duration_seconds"] = elapsed
        rows, self.pending = self.pending, []
        saved = await self.hass.async_add_executor_job(self.store.append, self.current.copy(), rows)
        self.current["size_bytes"] = saved["size_bytes"]

    async def _complete(self, session: dict) -> None:
        async with self.lock:
            if self.current is session:
                await self._finish("completed")

    async def _finish(self, reason: str) -> None:
        self.timer.cancel()
        self.unsubscribe()
        self.source.stop()
        self._sample(min(self.duration, self._elapsed()))
        self.current["reason"] = reason
        await self._write()
        self.recordings.insert(0, self.current)
        self.current = None
