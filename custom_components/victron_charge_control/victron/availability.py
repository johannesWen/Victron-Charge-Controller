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


def check_guards(readings) -> Guards:
    """Use only the selected settings service and the system service."""
    hub = readings["hub_mode"].value
    state = readings["battery_life"].value
    conflicts = []
    # Venus D-Bus ESS definitions. Modes 1 and 2 differ in phase compensation.
    # dbus-systemcalc-py/delegates/batterylife.py defines the state groups.
    if hub == 3:
        mode = "External control"
    elif hub not in (1, 2):
        mode = "Unknown Hub4 mode"
    elif state == 9:
        mode = "Keep batteries charged"
    elif state in range(1, 9):
        mode = "Optimized with BatteryLife"
    elif state in range(10, 13):
        mode = "Optimized without BatteryLife"
    else:
        mode = "Unknown BatteryLife state"
    if not mode.startswith("Optimized"):
        conflicts.append(mode)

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
