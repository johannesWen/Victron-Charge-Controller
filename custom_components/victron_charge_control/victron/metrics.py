"""Current-session GX observations."""

from dataclasses import dataclass, replace
from collections.abc import Callable
import sys

from .availability import Guards, check_guards


@dataclass(frozen=True)
class Role:
    """One exact D-Bus path, parameterized only by service instance."""

    path: str
    label: str
    unit: str = "W"
    required: bool = False
    nullable: bool = False

    @property
    def service(self) -> str:
        return self.path.partition("/")[0]


REQUIRED_MAX_AGE = 15
OPTIONAL_MAX_AGE = 120
CGWACS = "settings/{}/Settings/CGwacs"
GRID = "system/0/Ac/Grid"
GUARD_ROLES = {
    "hub_mode": Role(f"{CGWACS}/Hub4Mode", "Hub4 mode", ""),
    "battery_life": Role(f"{CGWACS}/BatteryLife/State", "BatteryLife state", ""),
    "dess_mode": Role("settings/{}/Settings/DynamicEss/Mode", "Dynamic ESS mode", ""),
    "dess_active": Role("system/0/DynamicEss/Active", "Dynamic ESS active", ""),
    "acquired": Role("system/0/DynamicEss/ChargeControlAcquired", "Charge control acquired", ""),
    "scheduled": Role("system/0/Control/ScheduledCharge", "Scheduled charge", ""),
    **{
        f"slot_{i}": Role(f"{CGWACS}/BatteryLife/Schedule/Charge/{i}/Day", f"Slot {i} day", "")
        for i in range(5)
    },
}
ROLES = {
    **GUARD_ROLES,
    "soc": Role("system/0/Dc/Battery/Soc", "Battery SOC", "%", required=True),
    "battery_power": Role("system/0/Dc/Battery/Power", "Battery power"),
    "ram": Role("hub4/{}/Overrides/Setpoint", "RAM AC grid", required=True, nullable=True),
    "permanent": Role(f"{CGWACS}/AcPowerSetPoint", "Permanent AC power", required=True),
    "feed_in": Role(f"{CGWACS}/MaxFeedInPower", "Maximum feed-in", required=True),
    "hold": Role("hub4/{}/Overrides/MaxDischargePower", "Discharge hold", nullable=True),
    "dc_pv": Role(f"{CGWACS}/OvervoltageFeedIn", "DC PV feed-in", ""),
    "minimum_soc": Role(f"{CGWACS}/BatteryLife/MinimumSocLimit", "Configured recovery minimum", "%"),
    "active_limit": Role("system/0/Control/ActiveSocLimit", "Active limit (diagnostic)", "%"),
    "phases": Role(f"{GRID}/NumberOfPhases", "Reported phases", ""),
    **{f"L{i}": Role(f"{GRID}/L{i}/Power", f"L{i}") for i in range(1, 4)},
    "meter_power": Role("grid/{}/Ac/Power", "Grid total"),
    "import": Role("grid/{}/Ac/Energy/Forward", "Grid import", "kWh"),
    "export": Role("grid/{}/Ac/Energy/Reverse", "Grid export", "kWh"),
}
RUNTIME_GUARD_PATHS = (ROLES["acquired"].path, ROLES["scheduled"].path)
SERVICES = {"settings": "settings", "hub4": "hub4", "grid": "meter"}


def valid_instance(value) -> bool:
    return (
        isinstance(value, str) and len(value) <= 10
        and value.isascii() and value.isdecimal() and str(int(value)) == value
    )


@dataclass(frozen=True)
class Reading:
    """One observation, with monotonic times from the reader connection."""

    state: str
    value: int | float | None
    received_at: float | None
    changed_at: float | None
    last_valid_at: float | None


class Reports:
    """Maintain the latest observation while forwarding even identical samples."""

    def __init__(self, clock: Callable[[], float], known_guards: set[str] | None = None) -> None:
        self._clock = clock
        self.known_guards = known_guards if known_guards is not None else set()
        self.readings: dict[str, Reading] = {}

    def record(self, path: str, value, now: float, error: str | None = None) -> Reading | None:
        parts = path.split("/", 2)
        if len(parts) != 3 or not valid_instance(parts[1]):
            return None
        key = next((key for key, role in ROLES.items() if role.path.format(parts[1]) == path), None)
        if key is None:
            return None
        if path in RUNTIME_GUARD_PATHS:
            self.known_guards.add(path)
        if error:
            state = error
        elif value is None and ROLES[key].nullable:
            state = "inactive"
        elif type(value) not in (int, float) or not -sys.float_info.max <= value <= sys.float_info.max:
            state = "invalid"
        elif key in GUARD_ROLES and not float(value).is_integer():
            state = "invalid"
        elif key in ("import", "export") and value < 0:
            state = "invalid"
        elif key == "dc_pv" and value not in (0, 1):
            state = "invalid"
        elif key == "phases" and value not in (1, 3):
            state = "invalid"
        elif key in ("hold", "feed_in") and value != -1 and value < 0:
            state = "invalid"
        elif key in ("soc", "minimum_soc", "active_limit") and not 0 <= value <= 100:
            state = "invalid"
        else:
            state = "valid"
        previous = self.readings.get(path)
        if state != "valid":
            value = None
        unchanged = previous and previous.state == state and previous.value == value
        reading = Reading(
            state, value, now,
            previous.changed_at if unchanged else now,
            now if state in ("valid", "inactive") else previous.last_valid_at if previous else None,
        )
        self.readings[path] = reading
        return reading

    def refresh_paths(self, binding: dict):
        """Refresh critical paths and only the selected source of grid power."""
        source = binding.get("grid_source")
        count = binding.get("phase_count")
        for key, role in ROLES.items():
            service = role.service
            instance = binding.get(SERVICES.get(service))
            if service != "system" and not valid_instance(instance):
                continue
            path = role.path.format(instance)
            if path in RUNTIME_GUARD_PATHS and path not in self.known_guards:
                continue
            if key == "meter_power":
                if source != "meter":
                    continue
            elif key in ("phases", "L1", "L2", "L3"):
                if source != "phases" or count not in ("1", "3"):
                    continue
                if count == "1" and key in ("L2", "L3"):
                    continue
            elif not role.required and key not in GUARD_ROLES:
                reading = self.readings.get(path)
                if reading is None:
                    continue
                # Allow time to retry before the 120-second freshness limit.
                if key != "battery_power" and self._clock() - reading.received_at < 60:
                    continue
            yield path

    def instances(self, service: str) -> list[str]:
        """Only recognized paths contribute service instances."""
        return sorted({
            path.split("/")[1] for path, reading in self.readings.items()
            if path.startswith(service + "/") and reading.state != "removed"
        }, key=int)

    def read(self, role: str, instance: str | None = None) -> Reading:
        reading = self.readings.get(ROLES[role].path.format(instance), MISSING)
        if reading.state == "missing" and ROLES[role].path in self.known_guards:
            return replace(reading, state="unavailable")
        if reading.received_at is not None and reading.state in ("valid", "inactive"):
            max_age = REQUIRED_MAX_AGE if ROLES[role].required or role in GUARD_ROLES else OPTIONAL_MAX_AGE
            if not 0 <= self._clock() - reading.received_at <= max_age:
                return replace(reading, state="stale", value=None)
        return reading

    def status(self, binding: dict) -> "Status":
        readings = {}
        for role, definition in ROLES.items():
            service = definition.service
            readings[role] = self.read(role, binding.get(SERVICES.get(service)))
        blockers = [
            role for role, definition in ROLES.items()
            if definition.required and readings[role].state not in ("valid", "inactive")
        ]
        return Status(readings, blockers, grid_power(binding, readings), check_guards(readings))


MISSING = Reading("missing", None, None, None, None)


@dataclass(frozen=True)
class Status:
    """Measurements and setup blockers for the confirmed binding."""

    readings: dict[str, Reading]
    blockers: list[str]
    grid_power: Reading
    guards: Guards

    def binding_errors(self, binding: dict) -> dict[str, str]:
        """Validate a wizard selection or a restored migration checkpoint."""
        errors = {}
        if self.blockers:
            errors["base"] = "gx_missing"
        if binding["recovery"] and self.readings["minimum_soc"].value is None:
            errors["recovery"] = "gx_minimum_missing"
        if binding["grid_source"] == "meter" and binding["meter"] == "none":
            errors["meter"] = "gx_meter_missing"
        if binding["grid_source"] == "phases" and binding["phase_count"] == "none":
            errors["phase_count"] = "gx_phase_missing"
        return errors


def grid_power(binding: dict, readings: dict[str, Reading]) -> Reading:
    """A phase sum is only as fresh as the oldest contributing power report."""
    if binding.get("grid_source") == "meter":
        return readings["meter_power"]
    if binding.get("grid_source") != "phases":
        return MISSING
    count = binding.get("phase_count")
    if count not in ("1", "3") or readings["phases"].value != int(count):
        return MISSING
    phases = [readings[f"L{i}"] for i in range(1, int(count) + 1)]
    for phase in phases:
        if phase.state != "valid":
            return phase
    power = sum(float(phase.value) for phase in phases)
    if not -sys.float_info.max <= power <= sys.float_info.max:
        return MISSING
    oldest = min(phase.received_at for phase in phases)
    return Reading("valid", power, oldest, max(phase.changed_at for phase in phases), oldest)
