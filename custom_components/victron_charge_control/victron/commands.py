"""Serialized GX requests and evidence from the independent reader."""

from collections.abc import Callable
from dataclasses import dataclass
from math import inf
from time import monotonic
from typing import Literal

from victron_mqtt import GenericOnOff, NotConnectedError, PublishError, WritableMetric

from .client import GXClient
from .metrics import Reading


@dataclass
class Command:
    """Confirmation describes an observed value, never authorship or power."""

    session: str | None
    sequence: int
    role: str
    instance: str | None
    requested: int | float
    value: int | None = None
    state: Literal[
        "pending", "sent", "confirmed", "mismatch", "timeout", "failed", "blocked",
    ] = "pending"
    sent_at: float | None = None
    deadline: float | None = None
    reads: int = 0
    observation: Reading | None = None
    reason: str | None = None
    verify_after: float | None = None

    @property
    def in_flight(self) -> bool:
        return self.state in ("pending", "sent")

    @property
    def failed(self) -> bool:
        return self.state in ("timeout", "mismatch", "failed")

    def evidence(self, now: float) -> dict:
        """Freeze only operator-visible fields, with observation age at capture."""
        return {
            "requested": self.requested,
            "value": self.value,
            "state": self.state,
            "reason": self.reason,
            "reads": self.reads,
            "observation": {
                "value": self.observation.value,
                "state": self.observation.state,
                "age": now - self.observation.received_at,
            } if self.observation else None,
        }

    def fail(self, reason: str) -> None:
        self.state = "failed"
        self.reason = reason


def _target(metric: WritableMetric | None, role: str, value: int | float) -> int | None:
    """Reduce magnitude to an integral device step. Never round into a sentinel."""
    if metric is None or type(value) not in (int, float) or not -inf < value < inf:
        return None
    if role == "dc_pv":
        return int(value) if value in (0, 1) else None
    low, high = metric.min_value, metric.max_value
    step = 1 if metric.step is None else metric.step
    if low is None or high is None or step < 1 or not float(step).is_integer():
        return None
    if role == "hold" or (role == "feed_in" and value < 0):
        return int(value) if value in (-1, 0) and low <= value <= high else None
    limited = min(max(value, low), high)
    target = int(limited / step) * int(step)
    if low <= target <= high and min(0, value) <= target <= max(0, value):
        return target
    return None


class Commands:
    """One writer on the event loop. Never wait for MQTT or queue retries."""

    def __init__(self, client: GXClient, clock: Callable[[], float] = monotonic) -> None:
        self._client = client
        self._clock = clock
        self._sequence = 0
        self.trace: Callable | None = None
        self.latest: dict[str, Command] = {}
        self._uncertain: set[str] = set()

    def observe(self, transition: str, command: Command | None = None, **context) -> None:
        if self.trace:
            self.trace(transition, command, **context)

    def cancel(self) -> None:
        """Invalidate all expectations on stop or a change of authority."""
        for command in self.latest.values():
            if command.in_flight:
                command.fail("Cancelled")
                self.observe("cancelled", command)
        self.latest.clear()

    def effective(self, role: str, value: int | float) -> int | None:
        """Preview the bounded device target without publishing."""
        return _target(self._client.metric(role), role, value)

    def _register(self, role: str, value: int | float) -> Command:
        previous = self.latest.get(role)
        if previous and previous.in_flight:
            previous.fail("Superseded")
            self.observe("superseded", previous)
        self._sequence += 1
        client = self._client
        command = Command(client.generation, self._sequence, role, client.instance(role), value)
        self.latest[role] = command
        return command

    def block(self, role: str, value: int | float, reason: str) -> Command:
        """Record a policy refusal without touching the device."""
        command = self._register(role, value)
        command.state = "blocked"
        command.reason = reason
        self.observe("blocked", command)
        return command

    def send(self, role: str, value: int | float, *, requested: int | float | None = None) -> Command:
        """Register before calling the public library setter."""
        requested = value if requested is None else requested
        metric = self._client.metric(role)
        target = _target(metric, role, value)
        if target is None:
            return self.block(role, requested, "Unsupported target, range or device step")
        status = self._client.status
        if status is None or not status.guards.clear:
            return self.block(role, requested, "GX authority unavailable")
        if status.readings[role].state not in ("valid", "inactive"):
            return self.block(role, requested, "GX target unavailable")
        previous = self.latest.get(role)
        command = self._register(role, requested)
        if command.session is None:
            command.fail("Lost GX session")
            self.observe("failed", command)
            return command
        command.value = target
        command.sent_at = self._clock()
        if role not in self._uncertain:
            command.verify_after = command.sent_at
        self._uncertain.add(role)
        command.deadline = command.sent_at + 2
        try:
            if role == "dc_pv":
                metric.set(GenericOnOff.ON if target else GenericOnOff.OFF)
            else:
                metric.set(target)
        except (NotConnectedError, PublishError, OSError, ValueError):
            command.fail("GX write failed")
        else:
            command.state = "sent"
        self.observe(command.state, command, metric=metric, refresh=bool(previous and previous.value == target))
        return command

    def tick(self) -> None:
        """Advance outstanding verification on a report or timer."""
        status = self._client.status
        now = self._clock()
        for role, command in self.latest.items():
            if command.state != "sent":
                continue
            if (
                status is None or command.session != self._client.generation
                or command.instance != self._client.instance(role)
            ):
                command.fail("Lost GX session or target")
                self.observe("failed", command)
                continue
            reading = status.readings[role]
            if (
                reading.received_at is not None
                and command.sent_at < reading.received_at <= min(command.deadline, now)
            ):
                fresh = reading != command.observation
                command.observation = reading
                if fresh:
                    self.observe("readback", command)
                if (
                    reading.state == "valid" and reading.value == command.value
                    and command.verify_after is not None
                    and reading.received_at > command.verify_after
                ):
                    self._uncertain.discard(role)
                    command.state = "confirmed"
                    self.observe("confirmed", command)
                    continue
            if now >= command.deadline:
                seen = command.observation
                different = seen and seen.state == "valid" and seen.value != command.value
                command.state = "mismatch" if different else "timeout"
                self.observe(command.state, command)
            elif command.reads < 2 and now >= command.sent_at + 0.5 + command.reads:
                command.reads += 1
                # No command ID comes back from GX. After a supersession or
                # failure, require a second observation following a new read.
                if command.observation and command.verify_after is None:
                    command.verify_after = now
                since = command.sent_at if command.reads == 1 else None
                if not self._client.request_read(role, since=since):
                    command.fail("GX read failed")
                self.observe("failed" if command.failed else "verify", command)
