"""Decision engine helpers.

Extracted from ``coordinator.py``. The helpers take the relevant
state and return the new state — the
coordinator's private methods stay as thin wrappers that apply the
returned values back to the coordinator instance, which keeps the
public/test surface (e.g. ``_determine_action()``, ``_charge_blocked_by_soc``)
identical to before the refactor.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from .const import (
    ACTION_CHARGE,
    ACTION_DISCHARGE,
    ACTION_IDLE,
    ACTION_PV_CHARGE,
    MODE_OFF,
)


@dataclass
class SocHysteresisState:
    """Latched SOC blocking flags updated by ``update_soc_hysteresis``."""

    charge_blocked_by_soc: bool
    discharge_blocked_by_soc: bool
    discharge_solar_only: bool


def charge_block_transition(soc: float | None, max_soc: float, hysteresis: float) -> bool | None:
    """Return a definitive Max SOC stop or release. Inside the band, retain the latch."""
    if soc is not None:
        if soc >= max_soc:
            return True
        if soc < max_soc - hysteresis:
            return False
    return None


def update_soc_hysteresis(
    soc: float,
    *,
    max_soc: float,
    min_soc: float,
    hysteresis: float,
    has_solar_surplus: bool,
    state: SocHysteresisState,
) -> SocHysteresisState:
    """Update SOC hysteresis blocked flags (Schmitt-trigger style).

    Full discharge changes to surplus-only at ``min_soc`` and resumes
    strictly above ``min_soc + hysteresis``. With a surplus sensor,
    export stops at ``max(0, min_soc - hysteresis)`` and can resume at
    ``min_soc``. Without that sensor it stops at ``min_soc`` and resumes
    strictly above the upper threshold. The lower cutoff takes priority
    when hysteresis is zero. Flags retain their values between thresholds.
    """
    crossing = charge_block_transition(soc, max_soc, hysteresis)
    charge_blocked = state.charge_blocked_by_soc if crossing is None else crossing

    stop_soc = max(0.0, min_soc - hysteresis) if has_solar_surplus else min_soc
    if soc <= stop_soc:
        discharge_blocked = True
    elif (has_solar_surplus and soc >= min_soc) or soc > min_soc + hysteresis:
        discharge_blocked = False
    else:
        discharge_blocked = state.discharge_blocked_by_soc

    if soc <= min_soc:
        discharge_solar_only = True
    elif soc > min_soc + hysteresis:
        discharge_solar_only = False
    else:
        discharge_solar_only = state.discharge_solar_only

    return SocHysteresisState(
        charge_blocked_by_soc=charge_blocked,
        discharge_blocked_by_soc=discharge_blocked,
        discharge_solar_only=discharge_solar_only,
    )


@dataclass(frozen=True)
class ActionDemand:
    """Current control settings, recovery demand and active slots."""

    mode: str
    pv_charge: bool
    charge: bool
    discharge: bool
    max_soc: float
    min_soc: float
    hysteresis: float
    has_solar_surplus: bool
    recovery_target: float | None = None
    recovery_allowed: bool = False
    recovery_paused: bool = False

    @property
    def charging_action(self) -> str | None:
        """Charge requested by these controls before applying the upper SOC latch."""
        if self.recovery_target is not None:
            return ACTION_CHARGE
        if self.pv_charge and not self.recovery_paused:
            return ACTION_PV_CHARGE
        return ACTION_CHARGE if self.charge else None

    def evaluate(
        self, soc: float | None, previous: SocHysteresisState,
    ) -> tuple[str, SocHysteresisState]:
        """Apply the SOC latches before choosing the highest-priority eligible action."""
        if self.mode == MODE_OFF or soc is None:
            return ACTION_IDLE, previous
        latches = update_soc_hysteresis(
            soc, max_soc=self.max_soc, min_soc=self.min_soc, hysteresis=self.hysteresis,
            has_solar_surplus=self.has_solar_surplus, state=previous,
        )
        charging = self.charging_action
        if charging is not None and not latches.charge_blocked_by_soc:
            return charging, latches
        if self.recovery_target is not None:
            return ACTION_IDLE, latches
        if self.discharge and not self.recovery_paused and not latches.discharge_blocked_by_soc:
            return ACTION_DISCHARGE, latches
        return ACTION_IDLE, latches


@dataclass
class DebounceState:
    """Latched state of the action-change debounce."""

    last_published_action: str | None
    pending_action: str | None
    pending_action_since: datetime | None


@dataclass
class DebounceResult:
    """Output of the action debounce."""

    published_action: str
    state: DebounceState


def resolve_published_action(
    live_action: str,
    *,
    control_mode: str,
    action_confirm_seconds: float,
    state: DebounceState,
    now: datetime,
    immediate: bool = False,
    discharge_blocked_by_soc: bool = False,
    charge_blocked_by_soc: bool = False,
) -> DebounceResult:
    """Apply the action-change debounce to a live decision-engine result.

    A new ``live_action`` must persist for ``action_confirm_seconds``
    before it replaces the currently published one. MODE_OFF bypasses
    the debounce and forces ``ACTION_IDLE`` immediately. SOC-blocked
    charge/discharge also stops immediately and clears pending transitions.
    The first call also publishes immediately (no prior state to confirm
    against).
    """
    checked_actions = (live_action,) if immediate else (live_action, state.last_published_action)
    if (
        control_mode == MODE_OFF
        or (discharge_blocked_by_soc and ACTION_DISCHARGE in checked_actions)
        or (charge_blocked_by_soc and any(a in (ACTION_CHARGE, ACTION_PV_CHARGE) for a in checked_actions))
    ):
        return DebounceResult(
            published_action=ACTION_IDLE,
            state=DebounceState(
                last_published_action=ACTION_IDLE,
                pending_action=None,
                pending_action_since=None,
            ),
        )

    if immediate or state.last_published_action in (None, live_action):
        return DebounceResult(
            published_action=live_action,
            state=DebounceState(
                last_published_action=live_action,
                pending_action=None,
                pending_action_since=None,
            ),
        )

    if state.pending_action != live_action:
        return DebounceResult(
            published_action=state.last_published_action,
            state=DebounceState(
                last_published_action=state.last_published_action,
                pending_action=live_action,
                pending_action_since=now,
            ),
        )

    elapsed = (now - state.pending_action_since).total_seconds()
    if elapsed >= action_confirm_seconds:
        return DebounceResult(
            published_action=live_action,
            state=DebounceState(
                last_published_action=live_action,
                pending_action=None,
                pending_action_since=None,
            ),
        )

    return DebounceResult(
        published_action=state.last_published_action,
        state=state,
    )


def battery_feedback_w(setting: float, readings: tuple[float, float]) -> float | None:
    """Return the correction only if it produces a finite unclamped target."""
    grid, battery = readings
    correction = grid - battery
    return correction if isfinite(setting + correction) else None


def compute_setpoint(
    action: str,
    *,
    is_reduced: bool = False,
    charge_power: float,
    discharge_power: float,
    idle_setpoint: float,
    min_grid_setpoint: float,
    max_grid_setpoint: float,
    charge_blocked_by_soc: bool,
    discharge_solar_only: bool,
    solar_surplus_mean: float | None,
    pv_charge_share: float,
    reduced_max_grid_feed_in: float,
    grid_consumer_offset: float = 0.0,
    battery_feedback: tuple[float, float] | None = None,
    site_load_w: float | None = None,
    meter_fallback: float | None = None,
    calculation: dict[str, float] | None = None,
    limits: dict[str, float] | None = None,
) -> float:
    """Compute the clamped grid setpoint for the given action.

    ``is_reduced`` is True when the reduced grid feed-in mode is active.
    PV-Charge, Discharge, and feedback-controlled Charge are clamped
    to the reduced export limit when ``is_reduced`` is true.
    ``battery_feedback`` contains grid watts (measured or last successfully
    written) and measured battery watts. It replaces surplus and consumer compensation.
    If supplied, ``calculation`` receives the signed additive terms.
    """
    setting = idle_setpoint
    pv_charge = surplus_contribution = 0.0
    surplus = solar_surplus_mean or 0.0
    if not isfinite(surplus) or surplus < 0.0:
        surplus = 0.0
    if action == ACTION_CHARGE:
        raw = setting = charge_power
    elif action == ACTION_PV_CHARGE:
        if charge_blocked_by_soc:
            raw = idle_setpoint
        else:
            f = max(0.0, min(1.0, pv_charge_share / 100.0))
            setting = f * idle_setpoint
            pv_charge = f * surplus
            surplus_contribution = -surplus
            raw = (1.0 - f) * (-surplus) + setting
    elif action == ACTION_DISCHARGE:
        surplus_contribution = -surplus
        setting = 0.0 if discharge_solar_only else -discharge_power
        if discharge_solar_only:
            raw = -surplus
        else:
            raw = -(discharge_power + surplus)
    else:
        raw = idle_setpoint

    feedback = None
    if battery_feedback is not None and (
        action == ACTION_CHARGE
        or (action == ACTION_DISCHARGE and not discharge_solar_only)
    ):
        feedback = battery_feedback_w(setting, battery_feedback)
    if feedback is not None:
        pv_charge = surplus_contribution = grid_consumer_offset = 0.0
        raw = setting + feedback
    meter_control = action == ACTION_CHARGE and (site_load_w is not None or meter_fallback is not None)
    if meter_control:
        raw = setting + site_load_w if site_load_w is not None else meter_fallback
        grid_consumer_offset = 0.0
        feedback = None

    raw += grid_consumer_offset
    unclamped = raw
    if is_reduced and (
        action in (ACTION_PV_CHARGE, ACTION_DISCHARGE)
        or (action == ACTION_CHARGE and (feedback is not None or meter_control))
    ):
        raw = max(raw, -reduced_max_grid_feed_in)

    target = max(min_grid_setpoint, min(raw, max_grid_setpoint))
    if limits is not None:
        limits.update(unconstrained_w=unclamped, after_feed_in_w=raw)
    if calculation is not None:
        if meter_control:
            if site_load_w is not None:
                calculation["site_load_w"] = site_load_w
            else:
                calculation["meter_fallback_w"] = meter_fallback - setting
        calculation.update(
            setting_w=setting,
            pv_charge_w=pv_charge,
            surplus_w=surplus_contribution,
            grid_consumer_w=grid_consumer_offset,
            battery_feedback_w=feedback or 0.0,
            limits_w=target - unclamped,
        )
    return target
