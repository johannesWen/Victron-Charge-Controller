"""Energy and cost tracking helpers.

Extracted from ``coordinator.py``. The helpers operate on plain values
that the coordinator threads in and out — they never reach back into
the coordinator instance, which keeps them unit-testable in isolation
while the coordinator's public/private surface stays unchanged.
"""

from __future__ import annotations

from datetime import datetime
from math import isfinite


def read_meter_delta(
    current_kwh: float | None, last_kwh: float | None,
) -> tuple[float | None, float | None]:
    """Return a new baseline and positive delta for either GX or external kWh."""
    if current_kwh is None or not isfinite(current_kwh) or current_kwh < 0:
        return None, None

    if last_kwh is None or not isfinite(last_kwh) or last_kwh < 0:
        return current_kwh, None

    delta_kwh = current_kwh - last_kwh
    if delta_kwh < 0 or not isfinite(delta_kwh):
        return current_kwh, None
    if delta_kwh == 0:
        return None, None

    return current_kwh, delta_kwh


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
