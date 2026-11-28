"""Energy and cost tracking helpers.

Extracted from ``coordinator.py``. The helpers operate on plain values
that the coordinator threads in and out — they never reach back into
the coordinator instance, which keeps them unit-testable in isolation
while the coordinator's public/private surface stays unchanged.
"""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any


def read_meter_delta(
    hass: Any,
    entity_id: str | None,
    last_kwh: float | None,
    *,
    last_unit: str | None = None,
) -> tuple[float | None, float | None, str | None]:
    """Return the updated kWh baseline, positive kWh delta and source unit.

    Unitless legacy meters are treated as kWh. An untagged saved baseline
    may be raw Wh, so establish a fresh baseline for an explicit Wh meter.
    """
    state = hass.states.get(entity_id) if entity_id else None
    if state is None:
        return None, None, None
    unit = state.attributes.get("unit_of_measurement")
    if unit is None:
        unit = "kWh"
    if unit not in ("kWh", "Wh"):
        return None, None, None
    try:
        current_kwh = float(state.state)
    except (ValueError, TypeError, OverflowError):
        return None, None, None
    if not isfinite(current_kwh):
        return None, None, None
    if unit == "Wh":
        current_kwh /= 1000

    previous_unit = "kWh" if last_unit is None else last_unit
    if last_kwh is None or not isfinite(last_kwh) or unit != previous_unit:
        return current_kwh, None, unit

    delta_kwh = current_kwh - last_kwh
    if delta_kwh < 0 or not isfinite(delta_kwh):
        return current_kwh, None, unit
    if delta_kwh == 0:
        return None, None, None

    return current_kwh, delta_kwh, unit


def accumulate_cost_tracking(
    *,
    consumption_delta_kwh: float | None,
    feed_in_delta_kwh: float | None,
    buy_price: float | None,
    sell_price: float | None,
    cost: float,
    revenue: float,
    import_kwh: float,
    export_kwh: float,
) -> tuple[float, float, float, float, bool]:
    """Update cumulative grid energy cost/revenue/import/export trackers.

    Returns ``(new_cost, new_revenue, new_import, new_export,
    baselines_changed)``. ``baselines_changed`` is True when at least
    one meter reading was applied (i.e. the caller should refresh
    ``_last_cost_update``).
    """
    if consumption_delta_kwh is not None:
        import_kwh += consumption_delta_kwh
        if buy_price is not None:
            amount = consumption_delta_kwh * buy_price
            if amount >= 0:
                cost += amount
            else:
                revenue -= amount

    if feed_in_delta_kwh is not None:
        export_kwh += feed_in_delta_kwh
        if sell_price is not None:
            amount = feed_in_delta_kwh * sell_price
            if amount >= 0:
                revenue += amount
            else:
                cost -= amount

    baselines_changed = consumption_delta_kwh is not None or feed_in_delta_kwh is not None
    return cost, revenue, import_kwh, export_kwh, baselines_changed


def _now() -> datetime:
    from homeassistant.util import dt as dt_util

    return dt_util.now()
