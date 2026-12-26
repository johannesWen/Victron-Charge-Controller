"""Freeze GX control transitions before a later report can replace them."""

from uuid import uuid4

from .const import MODE_OFF
from .victron.commands import Command
from .victron.metrics import ROLES, Reading, Status


class GXTrace:
    """Observe cached data only. Retain at most one command reference per role."""

    def __init__(self, coordinator, on_event, power) -> None:
        self.coordinator = coordinator
        self.on_event = on_event
        self.power = power
        self.runtime = coordinator.config_entry.runtime_data
        self.control = self.runtime.control
        self.previous_safety = None
        self.latest = {}
        self.suppressed = {}
        self.rechecked = {}

    def safety(self, status: Status | None) -> None:
        """Capture changes even while control is Off or waiting for cleanup."""
        try:
            control = self.control
            current = {
                "connected": status is not None,
                "channels": self.runtime.channels,
                "guards_clear": status.guards.clear if status else None,
                "conflicts": list(status.guards.conflicts) if status else [],
                "required_unavailable": status.blockers if status else [
                    key for key, role in ROLES.items() if role.required
                ],
                "mode": control.mode,
                "latched": control.latched,
                "reason": control.reason,
                "previous_mode": control.previous_mode,
                "conflict": control.conflict,
                "blocker": control.blocker,
                "warnings": control.warnings.copy(),
                "cleanup": list(control.cleanup),
            }
            if self.previous_safety == current:
                return
            self.previous_safety = current
            stamp = self.runtime.last_communication
            self.on_event("safety", {
                **current,
                "last_communication": stamp.isoformat(timespec="microseconds") if stamp else None,
            })
        except Exception:
            self.on_event("safety", None)

    def _time(self, stamp):
        return self.coordinator.gx_report_time(stamp).isoformat(timespec="microseconds") if stamp is not None else None

    def _observation(self, reading: Reading | None) -> dict | None:
        if not reading:
            return None
        return {
            "state": reading.state, "value": reading.value,
            "received_at": self._time(reading.received_at),
        }

    def __call__(self, transition: str, command: Command | None, **context) -> None:
        try:
            if transition == "suppressed":
                role = context["role"]
                previous = self.latest.get(role)
                linked = command and previous and command.sequence == previous[0] and command.value == context["effective"]
                evidence = self._reference() | context | {"command_id": previous[1]["command_id"] if linked else None}
                if evidence == self.suppressed.get(role):
                    return
                self.suppressed[role] = evidence
                status = self.runtime.status
                self.on_event("command", {
                    **evidence, "transition": transition,
                    "measured": self.power(status),
                    "limits": self.control.command_limits(status),
                    "observed": self._observation(status.readings[role] if status else None),
                })
            else:
                if transition == "recheck_verified":
                    # The policy continues to accept the result on subsequent ticks.
                    if self.rechecked.get(command.role) == command.sequence:
                        return
                    self.rechecked[command.role] = command.sequence
                self.on_event("command", self._command(transition, command, **context))
        except Exception:
            self.on_event("command", None)

    def _reference(self):
        decisions = getattr(self.coordinator, "decision_recorder", None)
        cleanup = self.control.mode == MODE_OFF
        return {"decision_id": decisions.decision_id if decisions and not cleanup else None, "cleanup": cleanup}

    def _command(self, transition, command, *, metric=None, refresh=False, reading=None):
        role = command.role
        status = self.runtime.status
        previous = self.latest.get(role)
        if previous is None or previous[0] != command.sequence:
            self.suppressed.pop(role, None)
            self.latest[role] = command.sequence, {
                **(self._reference() if transition != "existing" else {"decision_id": None, "cleanup": None}),
                "command_id": uuid4().hex,
                "refresh": refresh,
                "effective": command.value,
                "limits": self.control.command_limits(status) if transition != "existing" else None,
                "device": {
                    "minimum": metric.min_value,
                    "maximum": metric.max_value,
                    "step": metric.step if metric.step is not None else 1,
                } if metric else None,
            }
        seen = reading or command.observation
        return {
            **self.latest[role][1],
            "transition": transition,
            "role": role,
            "state": command.state,
            "requested": command.requested,
            "reads": command.reads,
            "elapsed_seconds": (
                round(self.control.now() - command.sent_at, 6) if command.sent_at is not None else None
            ),
            "deadline": self._time(command.deadline),
            "reason": command.reason,
            "sent_at": self._time(command.sent_at),
            "observed": self._observation(seen),
            "delay_seconds": (
                round(seen.received_at - command.sent_at, 6) if seen and not reading else None
            ),
            "measured": self.power(status),
        }
