"""Automatic capture settings and passive fault detection."""

from collections import deque
from datetime import datetime

TIMELINE_LIMIT = 64
TRIGGERS = {
    "trigger_watchdog": True, "trigger_disconnect": True, "trigger_verification": True,
    "trigger_conflict": True, "trigger_required_sensor": True,
    "trigger_action_changes": False, "trigger_oscillation": False,
    "trigger_feedback": False, "trigger_import_excess": False,
}
AUTOMATIC = {
    "automatic_enabled": False, "before_minutes": 15, "after_minutes": 5, "cooldown_minutes": 15,
    **TRIGGERS,
}


def needs_history(settings):
    return (
        settings.get("automatic_enabled") and settings["before_minutes"] > 0
        and (not settings.get("ring_enabled") or settings["ring_minutes"] < settings["before_minutes"])
    )


class IncidentRules:
    """Compare successive observations from the existing diagnostics stream."""

    def __init__(self, safety, coordinator):
        self.coordinator = coordinator
        self.import_start = self.last_meter = None
        self.import_count = 0
        self.feedback_since = None
        self.safety = safety
        self.failures = set()
        self.action = self.target = self.direction = None
        self.changes = deque(maxlen=6)
        self.swings = deque(maxlen=6)

    def observe(self, kind, data, at):
        if kind == "change" and "grid_power" in data:
            meter = data["grid_power"]
            if (not self.coordinator.grid_import_limit_enabled or self.coordinator.control_mode == "off"
                    or meter["state"] != "valid" or meter["value"] < self.coordinator.max_grid_setpoint + 250):
                self.import_start = None
            elif self.last_meter != meter["received_at"]:
                self.last_meter = meter["received_at"]
                if self.import_start is None or at - self.previous_import > 30:
                    self.import_start, self.import_count = at, 0
                self.previous_import = at
                self.import_count += 1
                if self.import_count >= 3 and at - self.import_start >= 10:
                    self.import_start = float("inf")
                    yield "import_excess", "trigger"
        if kind == "decision":
            if data["feedback_status"] != "fallback":
                self.feedback_since = None
            elif self.feedback_since is None:
                self.feedback_since = at
            elif at - self.feedback_since >= 30:
                self.feedback_since = float("inf")
                yield "feedback", "trigger"
            if data["dispatch"] is None or {"max_soc", "min_soc", "solar_only"} & set(data["reasons"]):
                self.action = self.target = self.direction = None
                self.changes.clear()
                self.swings.clear()
                return
            action, target = data["desired_action"], data["target_setpoint_w"]
            if self.action is not None and action != self.action:
                self.changes.append(at)
                if len(self.changes) == 6 and at - self.changes[0] <= 120:
                    yield "action_changes", "trigger"
            if self.target is not None and target != self.target:
                delta = target - self.target
                if abs(delta) < 500 or (delta > 0) == self.direction:
                    self.swings.clear()
                if abs(delta) >= 500:
                    self.direction = delta > 0
                    self.swings.append(at)
                    if len(self.swings) == 6 and at - self.swings[0] <= 120:
                        yield "oscillation", "trigger"
            self.action, self.target = action, target
        if kind == "command":
            role = data["role"]
            if data["transition"] in ("timeout", "mismatch", "failed"):
                if role in self.failures:
                    yield "verification", "trigger"
                self.failures.add(role)
            elif data["transition"] in ("confirmed", "recheck_verified"):
                self.failures.discard(role)
        if kind == "safety":
            previous, self.safety = self.safety, data
            if not previous:
                return
            if previous["latched"] != data["latched"]:
                yield "watchdog", "trigger" if data["latched"] else "recovered"
            if previous["connected"] != data["connected"]:
                yield "disconnect", "recovered" if data["connected"] else "trigger"
            conflict = bool(data["conflict"] or data["conflicts"])
            if conflict != bool(previous["conflict"] or previous["conflicts"]):
                yield "conflict", "trigger" if conflict else "recovered"
            if previous["connected"] and data["connected"]:
                missing = set(data["required_unavailable"])
                if missing - set(previous["required_unavailable"]):
                    yield "required_sensor", "trigger"
                elif previous["required_unavailable"] and not missing:
                    yield "required_sensor", "recovered"


def incident_limit_seconds(session):
    """Allow one hour of automatic sampling or a 30-minute manual extension."""
    live = 3600 if session.get("automatic") else session["duration_minutes"] * 60 + 1800
    return session.get("history_seconds", 0) + live


def remember_incident(session, data, now):
    events = session.get("incidents", [])
    if len(events) < TIMELINE_LIMIT:
        session["incidents"] = [*events, {**data, "timestamp": now.isoformat(timespec="microseconds")}]
    else:
        session["timeline_limited"] = True


class Cooldowns:
    """One fixed monotonic expiry per fault. Restore remaining time after a restart."""

    def __init__(self):
        self.by_fault = {}

    def rejected(self, session_id):
        """Keep the original expiry without routing events to an unsaved session."""
        for fault, (expiry, target, _) in self.by_fault.items():
            if target == session_id:
                self.by_fault[fault] = (expiry, None, None)

    def duration(self, fault, at, minutes):
        # Persist only the remaining cooldown when a repeat can finally be saved.
        if (group := self.by_fault.get(fault)) and group[1] is None and at < group[0]:
            return group[0] - at
        return minutes * 60

    def add(self, session, event, at):
        self.by_fault[event["fault"]] = (at + event["cooldown_seconds"], session["session_id"], event)

    def restore(self, sessions, at, now):
        for session in sessions:
            for event in session.get("incidents", []):
                if event["phase"] == "trigger":
                    age = max(0, (now - datetime.fromisoformat(event["timestamp"])).total_seconds())
                    self.add(session, event, at - age)

    def group(self, fault, at):
        if (group := self.by_fault.get(fault)) and group[1] is not None and at < group[0]:
            return group[1:]
        return None
