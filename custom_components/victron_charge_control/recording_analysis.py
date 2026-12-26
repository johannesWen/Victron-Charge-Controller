"""One bounded pass over filtered evidence from the selected recording interval."""

from collections import Counter, deque


def _first_step(window, row, seconds):
    """Return the first sequence of each complete, non-overlapping group."""
    at = row["elapsed_seconds"]
    window.append((at, row["sequence"]))
    # Restore recorded microsecond precision after float subtraction.
    if len(window) == window.maxlen and round(at - window[0][0], 6) <= seconds:
        first = window[0][1]
        window.clear()
        return first
    return None


class Findings:
    """Retrospective rules, independent of automatic capture and live control."""

    version = 1

    def __init__(self):
        self.severity = Counter()
        self.findings = []
        self.grid_configured = None
        self._reset()

    def _reset(self):
        self.latched = self.conflict = False
        self.timeouts = {}
        self.quality = {}
        self.protected = None
        self.entries = deque(maxlen=3)
        self._reset_steps()

    def _reset_steps(self):
        self.target = self.rising = None
        self.action = self.previous_action = None
        self.actions = deque(maxlen=6)
        self.swings = deque(maxlen=6)
        self.large = deque(maxlen=4)

    def _add(self, row, severity, rule, threshold, evidence):
        self.severity[severity] += 1
        if len(self.findings) < 50:
            self.findings.append({
                "timestamp": row["timestamp"], "sequence": row["sequence"], "severity": severity,
                "rule": rule, "version": self.version, "threshold": threshold, "evidence": evidence,
            })

    def observe(self, row):
        kind, data = row["kind"], row["data"]
        if kind == "command":
            self._command(row, data)
        elif kind == "decision":
            self._decision(row, data)
        elif kind in ("baseline", "sample", "change"):
            self._readings(row, data)
        elif kind == "safety":
            if data["latched"] and not self.latched:
                self._add(row, "critical", "Watchdog stop", "safety latch active",
                          data.get("reason") or "Reason unavailable")
            if data.get("conflict") and not self.conflict:
                self._add(row, "warning", "Possible competing writer", "RAM ownership conflict confirmed",
                          "GX safety check flagged a conflict · writer unknown")
            self.latched, self.conflict = data["latched"], data.get("conflict")
        elif kind == "gap":
            self._reset()
            self._add(row, "observation" if data.get("reason") == "cooldown" else "warning",
                      "Recording gap", "recorded interruption",
                      f'{data.get("reason", "missing observations")} · '
                      f'{data["from_seconds"]:.12g}–{data["to_seconds"]:.12g} s · '
                      f'dropped samples {data["dropped_samples"]} · dropped events {data["dropped_events"]} · '
                      f'unknown loss {data["unknown_loss"]}')

    def _decision(self, row, data):
        if data.get("dispatch") is None:
            self.protected = None
            self.entries.clear()
            self._reset_steps()
            return
        reasons = [reason for reason in data["reasons"] if reason in ("max_soc", "min_soc", "solar_only")]
        previous, self.protected = self.protected, bool(reasons)
        if reasons:
            if previous is False and (first := _first_step(self.entries, row, 600)) is not None:
                self._add(row, "observation", "Frequent SOC protection", "3 entries in 600 s",
                          f'first entry #{first} · {", ".join(reasons)} at {data["soc"]:g}% · '
                          f'{data["desired_action"]} · target {data["target_setpoint_w"]:g} W')
            self._reset_steps()
            return
        action = data["desired_action"]
        if action != self.action:
            if action != self.previous_action:
                self.actions.clear()
            if self.action is not None and (first := _first_step(self.actions, row, 120)) is not None:
                self._add(row, "warning", "Action oscillation", "6 alternating action changes in 120 s",
                          f"first step #{first} · latest {self.action} → {action}")
            self.previous_action, self.action = self.action, action
        old, self.target = self.target, data["target_setpoint_w"]
        if old is None or self.target is None or old == self.target:
            return
        delta = self.target - old
        if abs(delta) >= 1000 and (first := _first_step(self.large, row, 120)) is not None:
            self._add(row, "observation", "Large target changes", "4 steps ≥1000 W in 120 s",
                      f"first step #{first} · latest {old:g} → {self.target:g} W")
        if abs(delta) < 500 or (delta > 0) == self.rising:
            self.swings.clear()
        self.rising = delta > 0
        if abs(delta) >= 500 and (first := _first_step(self.swings, row, 120)) is not None:
            self._add(row, "warning", "Target oscillation", "6 alternating steps ≥500 W in 120 s",
                      f"first step #{first} · latest {old:g} → {self.target:g} W")

    def grid_source(self, data):
        """Keep source configuration across gaps and clipped snapshots."""
        if "grid_source" in data:
            self.grid_configured = data["grid_source"].get("value") in ("meter", "phases", "external")

    def _readings(self, row, data):
        self.grid_source(data)
        for role in ("soc", "grid_power", "battery_power", "grid_consumer_power", "solar_surplus"):
            if role not in data or (role == "grid_power" and self.grid_configured is False):
                continue
            reading = data[role]
            state = reading.get("state")
            if state == self.quality.get(role):
                continue
            self.quality[role] = state
            if state == "stale":
                self._add(row, "warning", "Stale sensor", "recorded freshness check failed",
                          f'{role} stale · age {reading.get("age_seconds")} s')
            elif state in ("missing", "unavailable", "removed", "invalid", "disconnected"):
                self._add(row, "warning", "Sensor unavailable", "recorded unusable reading", f"{role} {state}")

    def _command(self, row, data):
        role, transition = data["role"], data["transition"]
        unit = "" if role == "dc_pv" else " W"
        if transition in ("confirmed", "recheck_verified", "mismatch", "failed", "cancelled", "superseded"):
            self.timeouts.pop(role, None)
        if transition == "mismatch":
            self._add(row, "warning", "Verification mismatch", "valid readback differs from effective target",
                      f'{role} effective {data["effective"]}{unit}, observed {data["observed"]["value"]}{unit}')
        elif transition == "timeout":
            previous = self.timeouts.get(role)
            self.timeouts[role] = row["sequence"]
            deadline = data.get("deadline") or "unavailable"
            if previous is None:
                self._add(row, "warning", "Command timeout", "verification deadline passed",
                          f"{role} · deadline {deadline}")
            else:
                self._add(row, "warning", "Repeated timeouts", "2 consecutive timeouts for one role",
                          f"{role} · first #{previous} · deadline {deadline}")
        elif transition == "failed":
            self._add(row, "warning", "Command failed", "one failed command",
                      f'{role} · {data.get("reason") or "Reason unavailable"}')
