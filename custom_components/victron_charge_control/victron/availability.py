"""Decode GX control conflicts independently of measurement availability."""

from dataclasses import dataclass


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
        return "External control", False
    if hub not in (1, 2):
        return "Unknown Hub4 mode", False
    if state == 9:
        return "Keep batteries charged", False
    if state in range(1, 9):
        return "Optimized with BatteryLife", True
    if state in range(10, 13):
        return "Optimized without BatteryLife", True
    return "Unknown BatteryLife state", False


def check_guards(readings) -> Guards:
    """Use only the selected settings service and the system service."""
    mode, optimized = _ess_mode(readings["hub_mode"].value, readings["battery_life"].value)
    conflicts = [] if optimized else [mode]

    # dbus-systemcalc-py 2.199 and 2.257 (Venus 3.50/3.85), dynamicess.py
    # treats legacy Buy/Sell values 2 and 3 as off.
    dess = readings["dess_mode"].value
    if dess in (1, 4, 5):
        conflicts.append("Dynamic ESS enabled")
    elif dess not in (0, 2, 3):
        conflicts.append("Unknown Dynamic ESS mode")
    for key, label in (
        ("dess_active", "Dynamic ESS active"),
        ("acquired", "Dynamic ESS acquired control"),
        ("scheduled", "Scheduled charge active"),
    ):
        reading = readings[key]
        if key != "dess_active" and reading.state == "missing":
            continue  # Some releases never offer these additional runtime paths.
        if reading.value == 1:
            conflicts.append(label)
        elif reading.value != 0:
            conflicts.append(f"{label} unknown")
    for i in range(5):
        day = readings[f"slot_{i}"].value
        if day in range(10):
            conflicts.append(f"Charge slot {i} enabled")
        elif day not in range(-10, 0):
            conflicts.append(f"Charge slot {i} unknown")
    return Guards(mode, tuple(conflicts))
