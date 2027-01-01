"""Event-loop owner of direct GX control, watchdog and cleanup."""

import asyncio
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

from ..const import (
    CONTROL_MODES, DEFAULT_IDLE_SETPOINT, DEFAULT_MAX_GRID_SETPOINT,
    DEFAULT_MIN_GRID_SETPOINT, DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
    MODE_OFF, RAM_REFRESH_SECONDS,
)
from .availability import GUARD_CONFLICTS
from .client import GXClient
from .commands import Command, Commands
from .metrics import ROLES, Reading, Status


@dataclass(frozen=True)
class Targets:
    """Planner decision. Missing RAM means Idle, other omissions leave settings alone."""

    ram: int | float | None = None
    feed_in: int | float | None = None
    hold: bool = False
    dc_pv: bool | None = None
    deadband: float = 0
    price_unavailable: bool = False


_STORAGE_ERROR = "Uncertain GX control storage"
_RAM_FAILURE = "Two consecutive RAM verification failures"
_STOP_REASONS = {
    _STORAGE_ERROR, "GX connection lost", "GX disconnected", "Incomplete GX configuration",
    _RAM_FAILURE, "Unexpected RAM setpoint confirmed by reread",
    "RAM setpoint ownership uncertain", *GUARD_CONFLICTS,
}


def _stop_reason(reason: str) -> str:
    """Only restore controller-generated messages from a saved stop."""
    if reason.startswith("Unavailable GX readings: "):
        if all(key in ROLES for key in reason.removeprefix("Unavailable GX readings: ").split(", ")):
            return reason
    elif all(part in _STOP_REASONS for part in reason.split(", ")):
        return reason
    return "Unknown GX safety stop"


def _valid_ram_failure(command) -> bool:
    """Never re-publish arbitrary fields from stored command or observation data."""
    def number(value) -> bool:
        return type(value) in (float, int) and -math.inf < value < math.inf

    if not (
        isinstance(command, dict)
        and command.keys() == {"role", "state", "requested", "value", "reads", "reason", "observation"}
        and command["role"] == "ram" and command["state"] in ("failed", "timeout", "mismatch")
        and command["reason"] in (
            None, "Lost GX session", "Lost GX session or target", "GX read failed", "GX write failed",
        )
        and number(command["requested"])
        and (command["value"] is None or type(command["value"]) is int)
        and type(command["reads"]) is int and 0 <= command["reads"] <= 2
    ):
        return False
    seen = command["observation"]
    return seen is None or (
        isinstance(seen, dict) and seen.keys() == {"value", "state", "age"}
        and (seen["value"] is None or number(seen["value"]))
        and seen["state"] in ("valid", "inactive", "malformed", "removed", "invalid", "stale")
        and number(seen["age"]) and seen["age"] >= 0
    )


def _watchdog_event(event) -> dict | None:
    """Keep only recognized fields and canonical UTC times in published history."""
    if (
        not isinstance(event, dict) or not isinstance(event.get("reason"), str)
        or event.get("previous_mode") not in CONTROL_MODES
    ):
        return None
    timestamp = event.get("timestamp")
    if timestamp is not None:
        try:
            timestamp = datetime.fromisoformat(timestamp).astimezone(UTC).isoformat()
        except (ValueError, TypeError, OverflowError):
            timestamp = None
    restored = dict(reason=_stop_reason(event["reason"]), previous_mode=event["previous_mode"], timestamp=timestamp)
    if restored["reason"] == _RAM_FAILURE and _valid_ram_failure(event.get("command")):
        restored["command"] = event["command"]
    return restored


def _cap_export(target: int | float, limit: int | float | None) -> int | float:
    """Only a confirmed −1 permits unlimited export."""
    return target if limit == -1 else max(target, -(limit or 0))


def _validated_state(state: dict | None) -> dict | None:
    """Return a recognized safety record, or None when obligations are uncertain."""
    # Records predating price control contain only safety obligations.
    if not isinstance(state, dict) or not state:
        return state if state == {} else None
    state = {"confirmed_limit": None, "last_watchdog": None, **state}
    if (
        state.keys() == {
            "reason", "previous_mode", "permanent", "conflict", "ram", "hold",
            "feed_unverified", "confirmed_limit", "recheck_ram", "last_watchdog",
        }
        and (
            state["confirmed_limit"] is None
            or type(state["confirmed_limit"]) in (int, float)
            and (state["confirmed_limit"] == -1 or 0 <= state["confirmed_limit"] < math.inf)
        )
        and (
            state["reason"] is None and state["previous_mode"] is None
            and not state["conflict"]
            or isinstance(state["reason"], str) and state["reason"]
            and state["previous_mode"] in CONTROL_MODES
        )
        and (state["ram"] is None or type(state["ram"]) is int)
        and type(state["feed_unverified"]) is bool
        and type(state["permanent"]) is bool
        and type(state["recheck_ram"]) is bool
        and (not state["recheck_ram"] or state["ram"] is not None and not state["conflict"])
        and type(state["conflict"]) is bool and type(state["hold"]) is bool
    ):
        state["last_watchdog"] = _watchdog_event(state["last_watchdog"])
        if state["reason"]:
            state["reason"] = _stop_reason(state["reason"])
            if not state["last_watchdog"]:
                state["last_watchdog"] = dict(
                    reason=state["reason"], previous_mode=state["previous_mode"], timestamp=None,
                )
        return state
    return None


def _cleanup_targets(reset_ram: bool, permanent: bool, hold: bool) -> tuple[str, ...]:
    pending = []
    if reset_ram or permanent:
        pending.append("permanent")
    if reset_ram:
        pending.append("ram")
    if hold:
        pending.append("hold")
    return tuple(pending)


def saved_safety_status(state: dict | None) -> dict | None:
    """Expose saved evidence without constructing a controller or scheduling work."""
    if not (state := _validated_state(state)):
        return None
    return {
        "reason": state["reason"],
        "previous_mode": state["previous_mode"],
        "latched": state["reason"] is not None,
        "conflict": state["conflict"],
        "last_watchdog": state["last_watchdog"],
        "cleanup": list(_cleanup_targets(state["ram"] is not None, state["permanent"], state["hold"])),
    }


def can_retire_state(state: dict | None, resolved: bool) -> bool:
    """Even explicit resolution requires a readable record of the old obligations."""
    state = _validated_state(state)
    if state is None:
        return False
    return not state or resolved or not (
        state["hold"] or state["ram"] is not None or state["permanent"]
        or state["reason"] or state["conflict"] or state["feed_unverified"]
    )


class Control:
    """Handle reports and timer ticks in order, without waiting for readback."""

    def __init__(
        self, client: GXClient, state: dict | None, save: Callable[[dict], Awaitable[None]],
        notify: Callable[[], None], *, clock: Callable[[], float] = monotonic,
        grace: int = DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
        configured: bool = True, restoring: bool = False,
        idle: int | float = DEFAULT_IDLE_SETPOINT,
        minimum: int | float = DEFAULT_MIN_GRID_SETPOINT,
        maximum: int | float = DEFAULT_MAX_GRID_SETPOINT,
    ) -> None:
        self._configured = configured
        self._restoring = restoring
        self.set_limits(idle, minimum, maximum)
        self.ram_sent: Callable[[float | None, int, float], None] | None = None
        self._targets = Targets()
        self._closing = False
        self._ram: int | None = None
        self._issued_ram: int | None = None
        self._ram_confirmed = False
        self._hold = self._issued_hold = self._releasing = self._restored_hold = False
        self._permanent = False
        self._feed_unverified = False
        self._confirmed_limit: float | None = None
        self._flash_after = 0.0
        self._failed_ram = 0
        self._last_failure = None
        self._recheck: dict[str, tuple[int, float]] = {}
        self._deviation = None
        if not 0 <= grace <= 600:
            raise ValueError("Startup grace must be 0–600 seconds")
        self.commands = Commands(client, clock)
        self.on_safety: Callable[[Status | None], None] | None = None
        self._client = client
        self._generation = client.generation
        self._clock = clock
        self._grace = clock() + grace
        self._notify = notify
        self._save = save
        self._saving: asyncio.Task | None = None
        self._saved = state
        self._last_notice = None
        self.mode = MODE_OFF
        self.stop_id = uuid4().hex
        self.last_watchdog: dict | None = None
        self.reason: str | None = None
        self.previous_mode: str | None = None
        self.conflict = False
        self.warnings: dict[str, str] = {}
        self.blocker: str | None = None
        if state != {}:
            if (state := _validated_state(state)) is not None:
                self.reason = state["reason"]
                self.previous_mode = state["previous_mode"]
                self.last_watchdog = state["last_watchdog"]
                self.conflict = state["conflict"]
                self._ram = self._issued_ram = state["ram"]
                self._hold = self._issued_hold = self._releasing = self._restored_hold = state["hold"]
                self._permanent = state["permanent"]
                self._feed_unverified = state["feed_unverified"]
                self._confirmed_limit = state["confirmed_limit"]
                if self._permanent:
                    # Monotonic retry deadlines cannot cross a restart.
                    self._flash_after = clock() + 60
                if state["recheck_ram"]:
                    # Ignore snapshots predating this controller's fresh read.
                    self._deviation = clock()
                    self._client.request_read("ram")
            else:
                self._saved = None
                self.reason = _STORAGE_ERROR

    async def adopt_hold(self) -> bool:
        """Durably accept a verified legacy obligation before allowing any cleanup."""
        if not self._restoring or self._saved is None:
            return False
        if self._saved.get("hold"):
            return True  # Restart between the two store writes.
        if self._saved:
            return False  # Never replace an unrelated control record.
        self._hold = self._issued_hold = self._releasing = self._restored_hold = True
        record = self._record()
        try:
            await self._save(record)
        except Exception:
            return False
        self._saved = record
        return True

    def finish_restore(self, *, price_unavailable: bool) -> None:
        """Apply the price guard before the first tick can clean up restored RAM."""
        self._targets = Targets(price_unavailable=price_unavailable)
        self._restoring = False
        self.tick()

    def set_limits(self, idle: float, minimum: float, maximum: float) -> None:
        """Apply restored limits without changing operator settings."""
        if not minimum <= 0 <= maximum:
            raise ValueError("Grid limits must permit zero")
        self._minimum = minimum
        self._maximum = maximum
        self._idle = min(max(idle, minimum), maximum)

    def now(self) -> float:
        """Monotonic time on the same clock as GX reports and commands."""
        return self._clock()

    @property
    def waiting_for_idle(self) -> bool:
        """A missing or mismatched permanent fallback invalidates active feedback."""
        return self._permanent

    @property
    def latched(self) -> bool:
        return self.reason is not None

    @property
    def cleanup(self) -> tuple[str, ...]:
        if self.mode != MODE_OFF:
            return ()
        saved = self._saved or {}
        return _cleanup_targets(
            self._ram is not None or saved.get("ram") is not None,
            self._permanent or saved.get("permanent"),
            self._hold or saved.get("hold"),
        )

    def _record(self) -> dict:
        return dict(
            reason=self.reason, previous_mode=self.previous_mode, last_watchdog=self.last_watchdog,
            permanent=self._permanent, conflict=self.conflict, ram=self._ram, hold=self._hold,
            feed_unverified=self._feed_unverified, confirmed_limit=self._confirmed_limit,
            recheck_ram=self._deviation is not None and not self.conflict,
        )

    async def _store(self, record: dict) -> None:
        try:
            await self._save(record)
            self._saved = record
        except Exception:
            # The prior obligations may still be on disk even after a verified reset.
            self._permanent |= self._saved.get("permanent", False)
            self._hold |= self._saved.get("hold", False)
            if self._ram is None:
                self._ram = self._saved.get("ram")
            self._saved = None
            self._stop(_STORAGE_ERROR)
        finally:
            self._saving = None
        self.tick()

    async def flush(self) -> None:
        """Wait for ordered, durable state changes, including any queued during I/O."""
        while self._saving:
            await asyncio.shield(self._saving)

    def _stop(self, reason: str | None = None, *, failure: Command | None = None) -> None:
        # A safety event can interrupt the store before publication.
        if self._saved is not None:
            self._hold = self._issued_hold
            self._ram = self._issued_ram
        self.commands.cancel()
        self._failed_ram = 0
        self.warnings.clear()
        if reason:
            self.stop_id = uuid4().hex
            self.reason = reason
            self.previous_mode = self.mode
            self.last_watchdog = dict(
                reason=reason, previous_mode=self.mode, timestamp=datetime.now(UTC).isoformat(),
            )
            if failure:
                self.last_watchdog["command"] = {"role": failure.role, **failure.evidence(self._clock())}
        self.mode = MODE_OFF
        if self.on_safety:
            self.on_safety(self._client.status)

    def _verified_setting(self, role: str, reading: Reading) -> bool:
        """A late echo can prompt a fresh read but cannot confirm the command."""
        command = self.commands.latest.get(role)
        if not command or command.state in ("blocked", "confirmed"):
            self.warnings.pop(role, None)
            return True
        if command.in_flight:
            return False
        previous = self._recheck.get(role)
        if previous and previous[0] == command.sequence:
            if reading.received_at > previous[1]:
                self.commands.observe("recheck_verified", command, reading=reading)
                self.warnings.pop(role, None)
                return True
            return False
        if self._client.request_read(role):
            self._recheck[role] = (command.sequence, self._clock())
            self.commands.observe("recheck", command, reading=reading)
        else:
            self.commands.observe("recheck_failed", command, reading=reading)
        return False

    def _idle_target(self, status: Status) -> int | None:
        # Cancelling an outstanding feed-in change cannot authorize export.
        limit = None if self._feed_unverified else status.readings["feed_in"].value
        return self.commands.effective("permanent", self._bounded_export(self._idle, limit))

    def _bounded_export(self, target: float, limit: float | None) -> float:
        """During a price outage even a changed GX setting cannot relax the last clamp."""
        if self._targets.price_unavailable and self._confirmed_limit is not None:
            target = _cap_export(target, self._confirmed_limit)
        return _cap_export(target, limit)

    def command_limits(self, status: Status | None) -> dict:
        """Expose the current constraints without calculating another target."""
        return {
            "minimum": self._minimum,
            "maximum": self._maximum,
            "deadband": self._targets.deadband,
            "feed_in": status.readings["feed_in"].value if status and not self._feed_unverified else None,
            "price_outage_limit": self._confirmed_limit if self._targets.price_unavailable else None,
        }

    def _suppress(self, role, requested, effective, reason) -> None:
        if self.commands.trace:
            self.commands.observe(
                "suppressed", self.commands.latest.get(role), role=role, requested=requested, effective=effective, reason=reason,
            )

    def _ensure_idle(self, status: Status) -> int | None:
        """Only correct a fresh difference, at most once per minute."""
        idle = self._idle_target(status)
        reading = status.readings["permanent"]
        if idle is None or reading.state != "valid":
            self.commands.block("permanent", self._idle, "Idle target unavailable")
            return None
        if reading.value == idle:
            self._permanent = not self._verified_setting("permanent", reading)
            self._suppress("permanent", self._idle, idle, "Verification pending" if self._permanent else "Already matched")
            return None if self._permanent else idle
        self._permanent = True
        now = self._clock()
        if now >= self._flash_after:
            self.commands.send("permanent", idle, requested=self._idle)
            self._flash_after = now + 60
        else:
            self._suppress("permanent", self._idle, idle, "Permanent write cooldown")
        return None

    @property
    def confirmed_ram_target(self) -> int | None:
        """A verified value stays established during its unchanged refresh."""
        command = self.commands.latest.get("ram")
        if command and not command.failed and self._ram_confirmed and command.value == self._issued_ram:
            return self._issued_ram
        return None

    def _check_verification(self) -> None:
        ram = self.commands.latest.get("ram")
        if not ram:
            return
        if ram.state == "confirmed":
            self._ram_confirmed = True
            self._failed_ram = 0
        elif ram.failed and ram.sequence != self._last_failure:
            self._last_failure = ram.sequence
            self._failed_ram += 1
            if self._failed_ram >= 2:
                self._stop(_RAM_FAILURE, failure=ram)

    def _ownership(self, status: Status) -> bool:
        """A single out-of-order report suspends dispatch until a fresh read."""
        reading = status.readings["ram"]
        if reading.state not in ("valid", "inactive"):
            return False
        command = self.commands.latest.get("ram")
        if self._ram_confirmed and reading.value != self._issued_ram and self._deviation is None:
            self._deviation = self._clock()
            self._ram = self._issued_ram
            self._client.request_read("ram")
            if command:
                self.commands.observe("ownership_check", command, reading=reading)
        if self._deviation is not None and not self.conflict:
            if reading.received_at <= self._deviation:
                self.blocker = "Waiting for a fresh RAM ownership check"
                return False
            if reading.value != self._issued_ram:
                self.conflict = True
                self._deviation = reading.received_at
                if not self.latched:
                    self._stop("Unexpected RAM setpoint confirmed by reread")
                self._client.request_read("ram")
                return False
            self._deviation = None
        if self.mode == MODE_OFF:
            self._ram_confirmed = False
        if self.conflict and self._ram is not None and not command:
            if reading.state != "inactive" or reading.received_at == self._deviation:
                self.blocker = "Waiting for the competing RAM override to become inactive"
                return False
        if self.mode == MODE_OFF or self._issued_ram is None:
            idle = self._idle_target(status)
            if reading.value not in (None, idle) and (self.conflict or reading.value != self._issued_ram):
                self.blocker = "RAM setpoint ownership uncertain"
                if self.mode != MODE_OFF:
                    self._stop(self.blocker)
                return False
        return True

    def _refresh(self, role: str, target: int, requested: int | None = None) -> None:
        previous = self.commands.latest.get(role)
        if (
            previous is None or previous.value != target or previous.sent_at is None
            or self._clock() >= previous.sent_at + RAM_REFRESH_SECONDS
        ):
            prior = self._issued_ram
            if role == "ram" and prior is None and (status := self._client.status):
                prior = status.readings["ram"].value
            command = self.commands.send(role, target, requested=requested)
            if role == "ram" and self.ram_sent and command.state == "sent":
                self.ram_sent(prior, command.value, command.sent_at)
            if role == "ram" and self.mode != MODE_OFF and command.sent_at is not None:
                if self._issued_ram != command.value:
                    self._ram_confirmed = False
                self._issued_ram = command.value
            if role == "hold" and target == 0 and command.sent_at is not None:
                self._issued_hold = True
        else:
            self._suppress(role, target if requested is None else requested, target, "Refresh not due")

    def _discharge(self, status: Status, hold: bool) -> None:
        reading = status.readings["hold"]
        # A previous process may already have released the override without
        # persisting the result. A fresh inactive read needs no new command.
        if self._restored_hold and (reading.state == "inactive" or reading.value in (-1, 0)):
            self._restored_hold = False
            if reading.value != 0:
                self._hold = self._issued_hold = False
                return
        if self._releasing and not self._hold:
            if self._saving:
                return
            self._releasing = False
        if not self._issued_hold:
            if not hold:
                self._hold = False
                return
            if reading.state != "inactive" and reading.value != -1:
                self._hold = False
                self.warnings["hold"] = "Discharge override unavailable or already owned"
                return
        if self._hold and (self._releasing or not hold):
            self._releasing = True
            command = self.commands.latest.get("hold")
            if (
                command and command.value == -1 and command.state == "confirmed"
                and reading.value == -1
            ):
                self._hold = self._issued_hold = False
            elif reading.state == "inactive" or reading.value in (-1, 0):
                self._refresh("hold", -1)
            else:
                self.warnings["hold"] = "Cannot verify ownership for discharge release"
        elif hold:
            if not self._hold:
                self._hold = True
            elif reading.state != "inactive" and reading.value not in (0, -1):
                self.warnings["hold"] = "Discharge override unavailable or already owned"
            elif not self._saving and self._saved.get("hold"):
                self._refresh("hold", 0)

    def _setting(self, status: Status, role: str, requested: int | None) -> int | None:
        """Change only a verified difference. Never rely on an unresolved change."""
        reading = status.readings[role]
        if reading.state != "valid":
            self.warnings[role] = "GX setting unavailable"
            return None
        if requested is None:
            return reading.value if self._verified_setting(role, reading) else None
        target = self.commands.effective(role, requested)
        if target is None:
            self.commands.block(role, requested, "Unsupported setting")
            return None
        if reading.value != target:
            self._refresh(role, target, requested)
            return None
        if not self._verified_setting(role, reading):
            self._suppress(role, requested, target, "Verification pending")
            return None
        self._suppress(role, requested, target, "Already matched")
        return target

    def _active(self, status: Status) -> None:
        limit = self._setting(status, "feed_in", self._targets.feed_in)
        self._feed_unverified = limit is None
        if limit is not None and (
            self._targets.feed_in is not None
            or self._targets.price_unavailable and self._confirmed_limit is None
        ):
            self._confirmed_limit = limit
        idle = self._ensure_idle(status)
        # An owned hold still needs refresh or release while Idle is being corrected.
        self._discharge(status, self._targets.hold and (idle is not None or self._issued_hold))
        if idle is None:
            # A prior confirmed RAM command is still needed for takeover checks.
            self.blocker = "Waiting for permanent Idle"
            if "ram" not in self.commands.latest:
                self.commands.block("ram", self._idle, self.blocker)
            return
        if self._targets.dc_pv is not None and (not self._targets.dc_pv or limit is not None):
            self._setting(status, "dc_pv", int(self._targets.dc_pv))
        elif self._targets.dc_pv:
            self._suppress("dc_pv", 1, None, "Waiting for verified feed-in")
        target = self._targets.ram
        requested = idle if target is None else min(max(target, self._minimum), self._maximum)
        effective = self.commands.effective("ram", self._bounded_export(requested, limit))
        if effective is None:
            self.blocker = "RAM target unavailable"
            if "ram" not in self.commands.latest:
                self.commands.block("ram", requested, self.blocker)
            return
        prior = self.commands.latest.get("ram")
        if (
            prior and prior.state == "confirmed" and prior.value != effective
            and prior.requested != requested
            and abs(prior.value - effective) <= self._targets.deadband
            and self._clock() < prior.sent_at + RAM_REFRESH_SECONDS
            and self._minimum <= prior.value <= self._maximum
            and self.commands.effective("ram", self._bounded_export(prior.value, limit)) == prior.value
        ):
            self._suppress("ram", requested, prior.value, "Within deadband")
            return
        self._ram = effective
        if self._saved != self._record() or self._saving:
            return
        self._refresh("ram", effective, target)

    def _cleanup(self, status: Status) -> None:
        self._discharge(status, False)
        if self._ram is None and not self._permanent:
            return
        idle = self._ensure_idle(status)
        if self._ram is None or idle is None or status.readings["ram"].state not in ("valid", "inactive"):
            return
        command = self.commands.latest.get("ram")
        if command and command.state == "confirmed" and status.readings["ram"].value == idle:
            self._ram = self._issued_ram = None
        else:
            self._refresh("ram", idle)

    def _warnings(self) -> None:
        for role, command in self.commands.latest.items():
            if command.failed or command.state == "blocked":
                self.warnings[role] = command.reason or f"Verification {command.state}"
            elif command.state == "confirmed":
                self.warnings.pop(role, None)

    def tick(self) -> None:
        """Handle the current snapshot before resuming any deferred work."""
        if self._restoring:
            self.blocker = "Waiting for schedule and release evidence"
            return
        status = self._client.status
        generation = self._client.generation
        if generation != self._generation:
            self._generation = generation
            if self.mode != MODE_OFF:
                self._stop("GX connection lost")
            else:
                self.commands.cancel()
            status = None
        if self._saved is None:
            self.blocker = _STORAGE_ERROR
        elif not self._configured:
            self.blocker = "Incomplete GX configuration"
        elif status is None:
            self.blocker = "GX disconnected"
        elif not status.guards.clear:
            self.blocker = ", ".join(status.guards.conflicts)
        elif missing := [key for key in status.blockers if key != "feed_in"]:
            self.blocker = "Unavailable GX readings: " + ", ".join(missing)
        else:
            self.blocker = None
            self._grace = 0

        if self.mode != MODE_OFF and self.blocker:
            if not status or not status.guards.clear or self._clock() >= self._grace:
                self._stop(self.blocker)

        if self._configured and status and status.guards.clear and self._saved is not None:
            self.commands.tick()
            self._warnings()
            if self.mode != MODE_OFF:
                self._check_verification()
            if self._ownership(status):
                if self.mode == MODE_OFF:
                    self._cleanup(status)
                elif not self.blocker:
                    self._active(status)
        outstanding = self.latched or self._hold or self._ram is not None or self._permanent
        record = self._record() if outstanding or self._confirmed_limit is not None or self.last_watchdog else {}
        if self._saved is not None and not self._saving and record != self._saved:
            self._saving = asyncio.create_task(self._store(record))
        notice = (self.mode, self.reason, self.conflict, self.cleanup, self.blocker, self.warnings.copy())
        if self.on_safety:
            self.on_safety(status)
        if self._last_notice != notice:
            self._last_notice = notice
            self._notify()

    def select(self, mode: str, targets: Targets | None = None) -> bool:
        """Select an operating mode independently of deliberate latch release."""
        if mode == MODE_OFF:
            # Off still receives price updates. Shutdown has no new decision.
            if targets is not None:
                self._targets = targets
            if self.mode != MODE_OFF:
                self._stop()
        elif (
            self._restoring or not self._configured or self._closing
            or mode not in CONTROL_MODES or self.latched or self.cleanup
            or self.mode == MODE_OFF and self._saving
        ):
            return False
        else:
            if self.mode == MODE_OFF:
                # A cleanup echo does not confirm the next active request.
                self.commands.cancel()
            self.mode = mode
            self._targets = targets or Targets()
        self.tick()
        return self.mode == mode

    def release(self) -> bool:
        """A successful release leaves control Off until a separate mode choice."""
        self.tick()
        if self._closing or not self.latched or self.blocker or self.cleanup or self._saving:
            return False
        self.conflict = False
        self._deviation = None
        self.reason = self.previous_mode = None
        self.tick()
        return True

    def retire(self, resolved: bool) -> bool:
        """Freeze a reviewed Off controller while its replacement is installed."""
        if self.mode != MODE_OFF or self._saving or self._closing:
            return False
        if not can_retire_state(self._saved, resolved) or not resolved and (self.cleanup or self.latched):
            return False
        self._closing = self._restoring = True
        self.commands.cancel()
        return True

    async def shutdown(self) -> None:
        """Give safety cleanup one verification window while MQTT is still live."""
        self._closing = True
        self.select(MODE_OFF)
        deadline = monotonic() + 2
        while self.cleanup and monotonic() < deadline and any(
            command.state == "sent" for command in self.commands.latest.values()
        ):
            await asyncio.sleep(0.1)
            self.tick()
        await self.flush()
