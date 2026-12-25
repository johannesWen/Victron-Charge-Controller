"""Decode GX control conflicts independently of measurement availability."""

from dataclasses import dataclass


_EXTERNAL = "External control"
_UNKNOWN_HUB = "Unknown Hub4 mode"
_KEEP_CHARGED = "Keep batteries charged"
_UNKNOWN_BATTERYLIFE = "Unknown BatteryLife state"
_DESS_ENABLED = "Dynamic ESS enabled"
_UNKNOWN_DESS = "Unknown Dynamic ESS mode"
_RUNTIME_GUARDS = {
    key: (label, f"{label} unknown") for key, label in (
        ("dess_active", "Dynamic ESS active"),
        ("acquired", "Dynamic ESS acquired control"),
        ("scheduled", "Scheduled charge active"),
    )
}
_CHARGE_SLOTS = tuple((f"Charge slot {i} enabled", f"Charge slot {i} unknown") for i in range(5))
GUARD_CONFLICTS = {
    _EXTERNAL, _UNKNOWN_HUB, _KEEP_CHARGED, _UNKNOWN_BATTERYLIFE, _DESS_ENABLED, _UNKNOWN_DESS,
    *(reason for pair in (*_RUNTIME_GUARDS.values(), *_CHARGE_SLOTS) for reason in pair),
}


@dataclass(frozen=True)
class Guards:
    """An empty conflict list requires affirmative evidence from every required guard."""

    mode: str
    conflicts: tuple[str, ...]

    @property
    def clear(self) -> bool:
        return not self.conflicts


def _ess_mode(hub, state) -> tuple[str, bool]:
    """Decode the display name and eligibility from the Venus D-Bus values."""
    # Hub4 modes 1 and 2 differ in phase compensation. dbus-systemcalc-py
    # delegates/batterylife.py defines the state groups.
    if hub == 3:
        return _EXTERNAL, False
    if hub not in (1, 2):
        return _UNKNOWN_HUB, False
    if state == 9:
        return _KEEP_CHARGED, False
    if state in range(1, 9):
        return "Optimized with BatteryLife", True
    if state in range(10, 13):
        return "Optimized without BatteryLife", True
    return _UNKNOWN_BATTERYLIFE, False


def check_guards(readings) -> Guards:
    """Use only the selected settings service and the system service."""
    mode, optimized = _ess_mode(readings["hub_mode"].value, readings["battery_life"].value)
    conflicts = [] if optimized else [mode]

    # dbus-systemcalc-py 2.199 and 2.257 (Venus 3.50/3.85), dynamicess.py
    # treats legacy Buy/Sell values 2 and 3 as off.
    dess = readings["dess_mode"].value
    if dess in (1, 4, 5):
        conflicts.append(_DESS_ENABLED)
    elif dess not in (0, 2, 3):
        conflicts.append(_UNKNOWN_DESS)
    for key, (label, unknown) in _RUNTIME_GUARDS.items():
        reading = readings[key]
        if key != "dess_active" and reading.state == "missing":
            continue  # Some releases never offer these additional runtime paths.
        if reading.value == 1:
            conflicts.append(label)
        elif reading.value != 0:
            conflicts.append(unknown)
    for i, (enabled, unknown) in enumerate(_CHARGE_SLOTS):
        day = readings[f"slot_{i}"].value
        if day in range(10):
            conflicts.append(enabled)
        elif day not in range(-10, 0):
            conflicts.append(unknown)
    return Guards(mode, tuple(conflicts))
