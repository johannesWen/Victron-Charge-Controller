"""Track whole-site import within fixed meter-clock quarters."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from math import isfinite

QUARTER = timedelta(minutes=15)


def _quarter_start(at: datetime) -> datetime:
    return at.replace(minute=at.minute // 15 * 15, second=0, microsecond=0).astimezone(UTC)


class PeakBudget:
    """Account for timestamped readings in the meter's local timezone."""

    def __init__(self, *, max_sample_age: timedelta) -> None:
        self._max_sample_age = max_sample_age
        self._through: datetime | None = None
        self._quarter: datetime | None = None
        self._imported_wh = 0.0
        self._complete = False
        self._power_at: datetime | None = None
        self._watts: float | None = None
        self._import_anchor: tuple[float, float] | None = None
        self._last_import: tuple[datetime, float | None, tuple[float, bool]] | None = None

    def observe_power(self, at: datetime, watts: float | None) -> None:
        """Apply a signed W report from its measurement time forward."""
        stamp = at.astimezone(UTC)
        if self._power_at is not None and stamp < self._power_at:
            return
        watts = max(0.0, watts) if watts is not None and isfinite(watts) else None
        if (stamp, watts) == (self._power_at, self._watts):
            return
        if not self._advance(at, stamp):
            # The live sample is usable, but the earlier estimate cannot be revised.
            self._complete = False
            if self._last_import is not None:
                last_stamp, last_total, (prior_wh, _) = self._last_import
                self._last_import = (last_stamp, last_total, (prior_wh, False))
        self._power_at = stamp
        self._watts = watts

    def observe_import(self, at: datetime, total_wh: float | None) -> None:
        """Apply a whole-site cumulative import report in Wh, if available."""
        stamp = at.astimezone(UTC)
        if not self._advance(at, stamp):
            return
        if total_wh is not None and (not isfinite(total_wh) or total_wh < 0):
            total_wh = None
        last_total = None
        if self._last_import is not None:
            last_stamp, last_total, prior_usage = self._last_import
            if last_stamp == stamp:
                if total_wh != last_total:
                    self._imported_wh, self._complete = prior_usage
                    self._import_anchor = None
                return

        self._last_import = (stamp, total_wh, (self._imported_wh, self._complete))
        if total_wh is None:
            self._import_anchor = None
            return
        if self._import_anchor is None or last_total is None or total_wh < last_total:
            self._import_anchor = (total_wh, self._imported_wh) if self._complete else None
            return

        anchor_total_wh, anchor_usage_wh = self._import_anchor
        counter_wh = anchor_usage_wh + (total_wh - anchor_total_wh)
        # A fixed anchor avoids counting delayed increments on top of overlapping power usage.
        if counter_wh > self._imported_wh:
            self._imported_wh = counter_wh
            self._complete = self._complete or total_wh > last_total

    def reset_import_anchor(self) -> None:
        """Discard the counter baseline and replay state, preserving quarter usage."""
        self._import_anchor = None
        self._last_import = None

    def allowance(self, now: datetime, limit_w: float) -> float | None:
        """Return the remaining average W allowance, or None without fresh power.

        Incomplete history limits headroom, but already measured import still spends the budget.
        """
        stamp = now.astimezone(UTC)
        if (self._through is not None and stamp < self._through) or not self._fresh(stamp):
            return None
        quarter = _quarter_start(now)
        imported_wh, complete = self._usage_at(stamp, quarter)
        remaining = quarter + QUARTER - stamp
        allowance_w = max(0.0, limit_w / 4 - imported_wh) / (remaining.total_seconds() / 3600)
        return allowance_w if complete else min(limit_w, allowance_w)

    def _fresh(self, stamp: datetime) -> bool:
        return (
            self._watts is not None
            and self._power_at is not None
            and stamp - self._power_at <= self._max_sample_age
        )

    def _usage_at(self, stamp: datetime, quarter: datetime) -> tuple[float, bool]:
        imported_wh = self._imported_wh if quarter == self._quarter else 0.0
        complete = quarter != self._quarter or self._complete
        start = max(self._through or quarter, quarter)
        if stamp == start:
            return imported_wh, complete
        if not self._fresh(stamp):
            return imported_wh, False
        assert self._watts is not None
        return imported_wh + self._watts * ((stamp - start).total_seconds() / 3600), complete

    def _advance(self, at: datetime, stamp: datetime) -> bool:
        if self._through is not None and stamp < self._through:
            return False
        quarter = _quarter_start(at)
        self._imported_wh, self._complete = self._usage_at(stamp, quarter)
        if quarter != self._quarter:
            self._import_anchor = None
        self._quarter = quarter
        self._through = stamp
        return True
