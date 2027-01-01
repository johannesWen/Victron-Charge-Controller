"""Data update coordinator for Victron Charge Control.

Runs the decision engine every 60 seconds and whenever relevant entities change.
Manages the schedule (charge/discharge hours) and computes the target setpoint.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Context, CoreState, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    ACTION_BLOCKED,
    ACTION_CHARGE,
    ACTION_DISCHARGE,
    ACTION_IDLE,
    ACTION_PV_CHARGE,
    CONF_GRID_POWER_ENTITY,
    CONF_SOC_RECOVERY_OFFSET,
    CONF_SOC_RECOVERY_TARGET_OFFSET,
    CONF_EPEX_SPOT_ENTITY,
    CONF_EPEX_EXPORT_ENTITY,
    CONF_IMPORT_PRICE_FORMULA,
    CONF_EXPORT_PRICE_FORMULA,
    CONF_GRID_CONSUMPTION_ENTITY,
    CONF_GRID_CONSUMER_ENTITY,
    CONF_GRID_FEED_IN_ENERGY_ENTITY,
    CONF_SOLAR_SURPLUS_ENTITY,
    DEFAULT_ACTION_CONFIRM_SECONDS,
    DEFAULT_CHARGE_POWER,
    DEFAULT_CHARGE_PRICE_THRESHOLD,
    DEFAULT_CHEAPEST_HOURS,
    DEFAULT_DEADBAND,
    DEFAULT_DISCHARGE_POWER,
    DEFAULT_DISCHARGE_PRICE_THRESHOLD,
    DEFAULT_EXPENSIVE_HOURS,
    DEFAULT_GRID_FEED_IN_PRICE_THRESHOLD,
    DEFAULT_IDLE_SETPOINT,
    DEFAULT_MAX_GRID_FEED_IN,
    DEFAULT_MAX_GRID_SETPOINT,
    DEFAULT_MAX_SOC,
    DEFAULT_MIN_GRID_SETPOINT,
    DEFAULT_MIN_SOC,
    DEFAULT_SOC_RECOVERY_OFFSET,
    DEFAULT_SOC_RECOVERY_TARGET_OFFSET,
    DEFAULT_PV_CHARGE_SHARE,
    DEFAULT_REDUCED_GRID_FEED_IN,
    DEFAULT_REPLAN_HOURS,
    DEFAULT_SOC_HYSTERESIS,
    DOMAIN,
    CONF_REPLAN_TARIFFS,
    EPEX_ATTR_DATA,
    EPEX_KEY_PRICE,
    EPEX_KEY_PRICE_EUR,
    MAX_FIXED_PLANS,
    MODE_AUTO,
    MODE_FORCE_CHARGE,
    MODE_FORCE_DISCHARGE,
    MODE_MANUAL,
    MODE_OFF,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
    RAM_REFRESH_SECONDS,
)

from .migration import consume_resume, requires_manual_activation
from .solar import sample_solar_surplus
from .epex import (
    EpexSource,
    PriceInterval,
    extract_price_ct,
    find_epex_data,
    get_entity_float,
    normalize_price_eur_per_kwh,
    parse_epex_start_time,
    price_reference_bounds,
    price_timeline,
)
from .schedule import (
    ScheduleSlot,
    active_slot,
    apply_fixed_plan,
    clean_expired_slots,
    clear_all as schedule_clear_all,
    local_hour_slots,
    normalize_blocked_hours,
    normalize_fixed_plan,
    normalize_fixed_plan_name,
    set_charge_slots,
    set_discharge_slots,
    set_hour_action as schedule_set_hour_action,
    slot_attributes,
    sort_slots,
    subtract_slots,
    today_str as schedule_today_str,
    toggle_hour as schedule_toggle_hour,
    valid_slot,
)
from .persistence import (
    ScheduleStore as Store,
    apply_loaded_plan,
    build_plan_payload,
    deserialize_hours,
    deserialize_slots,
    serialize_slots,
)
from .energy import accumulate_cost_tracking, read_meter_delta
from .decision import (
    ActionDemand,
    DebounceState,
    SocHysteresisState,
    battery_feedback_w,
    charge_block_transition,
    compute_setpoint as decision_compute_setpoint,
    resolve_published_action as decision_resolve_published_action,
    update_soc_hysteresis as decision_update_soc_hysteresis,
)
from .victron import is_direct_operator
from .victron.control import Targets
from .victron.metrics import MISSING, REQUIRED_MAX_AGE, ROLES, Reading, Reports

from .planning import calculate_auto_schedule as planning_calculate_auto_schedule
from .forecast import SolcastForecastCoordinator

_LOGGER = logging.getLogger(__name__)

MAX_POWER_REPORT_AGE = timedelta(seconds=120)
_MAX_GRID_BATTERY_SKEW = timedelta(seconds=12)
_PHASE_PATHS = frozenset(ROLES[key].path for key in ("L1", "L2", "L3"))
_PHASE_WINDOW_SECONDS = 0.1
_MAX_SOC_STOPS = ("paused_by_max_soc", "awaiting_restart")
_CHARGING_ACTIONS = (ACTION_CHARGE, ACTION_PV_CHARGE)

type _TariffSaveRequest = tuple[Mapping[str, Any], dict[str, list[str]] | None]


@dataclass(frozen=True)
class _RecoveryCheckpoint:
    """Recovery intent and any Max SOC stop that survives its cancellation."""

    active: bool = False
    max_soc_stop: str | None = None

    @classmethod
    def from_plan(cls, data: Any) -> _RecoveryCheckpoint:
        if not isinstance(data, dict):
            return cls()
        recovery = data.get("soc_recovery")
        stop = recovery if recovery in _MAX_SOC_STOPS else data.get("max_soc_stop")
        return cls(recovery in ("active", *_MAX_SOC_STOPS), stop if stop in _MAX_SOC_STOPS else None)

    def write_to(self, payload: dict[str, Any]) -> None:
        if self.active:
            payload["soc_recovery"] = self.max_soc_stop or "active"
        elif self.max_soc_stop:
            payload["max_soc_stop"] = self.max_soc_stop

    def update(self, active: bool, blocked: bool, awaiting_restart: bool) -> _RecoveryCheckpoint:
        # Only a stop inherited from a recovery needs to outlive that intent.
        if not (active or self.active or self.max_soc_stop):
            return self
        if blocked:
            stop = "paused_by_max_soc"
        elif awaiting_restart:
            stop = "awaiting_restart"
        else:
            stop = None
        return _RecoveryCheckpoint(active, stop)


@dataclass(frozen=True)
class _ChargeCandidate:
    """The uninterrupted request that can satisfy Max SOC restart confirmation."""

    action: str
    since: datetime

    @staticmethod
    def observe(previous: _ChargeCandidate | None, action: str | None, now: datetime) -> _ChargeCandidate | None:
        if action is None:
            return None
        if previous is not None and previous.action == action:
            return previous
        return _ChargeCandidate(action, now)


@dataclass
class _SocObservations:
    """Recovery intent, upper latch and continuous charging demand between control ticks.

    Until the Store identifies the initial recovery intent, the same schedule
    can mean PV Charge in ordinary control and grid Charge during recovery.
    Keep the uninterrupted candidate for each possible initial intent.
    """

    active: bool | None = None
    charge_blocked: bool | None = None
    awaiting_restart: bool | None = None
    cutoff_known: bool = False
    released_at: datetime | None = None
    without_recovery: _ChargeCandidate | None = None
    with_recovery: _ChargeCandidate | None = None
    controls_before_release: ActionDemand | None = None

    def candidate(self, stored_active: bool) -> _ChargeCandidate | None:
        return self.with_recovery if stored_active else self.without_recovery

    def recently_released(self, now: datetime, confirm_seconds: float) -> bool:
        return (
            self.cutoff_known and self.released_at is not None
            and (now - self.released_at).total_seconds() < confirm_seconds
        )

    def charge_request_changed(self, now: datetime, confirm_seconds: float) -> None:
        if self.recently_released(now, confirm_seconds):
            self.awaiting_restart = True

    def observe(
        self, *, intent: bool | None, charge_block: bool | None, ordinary: str | None,
        recovering: str | None, now: datetime,
    ) -> None:
        if intent is not None:
            self.active = intent
        if charge_block is not None:
            if charge_block:
                self.cutoff_known = True
                self.awaiting_restart = True
                self.released_at = None
            elif self.charge_blocked is not False:
                # The Store may later confirm a cutoff that preceded the first sample.
                self.released_at = now
            self.charge_blocked = charge_block
        if self.charge_blocked is not False:
            ordinary = recovering = None
        self.without_recovery = _ChargeCandidate.observe(
            self.without_recovery, recovering if self.active is True else ordinary, now,
        )
        self.with_recovery = _ChargeCandidate.observe(
            self.with_recovery, ordinary if self.active is False else recovering, now,
        )


@dataclass(frozen=True)
class PowerReport:
    watts: float
    reported: datetime

    def newer_than(self, consumed: datetime | None) -> bool:
        return consumed is None or self.reported > consumed


@dataclass(frozen=True)
class _PowerRange:
    low: float
    high: float

    def including(self, watts: float) -> _PowerRange:
        return _PowerRange(min(self.low, watts), max(self.high, watts))

    def clamp(self, watts: float) -> float:
        return max(self.low, min(watts, self.high))

    def union(self, other: _PowerRange) -> _PowerRange:
        return _PowerRange(min(self.low, other.low), max(self.high, other.high))

    def intersect(self, other: _PowerRange) -> _PowerRange | None:
        low, high = max(self.low, other.low), min(self.high, other.high)
        return _PowerRange(low, high) if low <= high else None

    def minus(self, other: _PowerRange) -> _PowerRange:
        return _PowerRange(self.low - other.high, self.high - other.low)


@dataclass(frozen=True)
class _SiteLoad:
    """Estimated site load and, during an ambiguous ramp, possible battery power."""

    watts: _PowerRange
    battery: _PowerRange | None = None
    load_if_battery_steady: _PowerRange | None = None

    @classmethod
    def estimated(cls, watts: float) -> _SiteLoad:
        return cls(_PowerRange(watts, watts))

    def observe_ramp(
        self, previous: float, measured: float, response: float, targets: _PowerRange,
    ) -> _SiteLoad | None:
        # Grid = site + battery. The battery can stay where it was or move
        # toward any outstanding net target before the next meter report.
        motion = targets.including(previous)
        reachable = motion.minus(self.watts)
        if self.battery is not None:
            reachable = reachable.intersect(self.battery)
            if reachable is None:
                return None
        observed = _PowerRange(measured, measured).minus(reachable)
        overlap = observed.intersect(self.watts)
        # A stationary battery puts the whole meter delta in the site load.
        delta = measured - previous
        stationary_load = _PowerRange(self.watts.low + delta, self.watts.high + delta).intersect(observed)
        if overlap is None or response != measured:
            # A superseded command can mimic a load change while the battery
            # is stationary. Retain both explanations outside the latest ramp.
            battery = reachable.union(targets.minus(observed))
            load = observed
        else:
            battery = self.battery or reachable
            load = observed if self.battery is None else overlap
            if stationary_load is not None:
                load = load.union(stationary_load)
        if not all(math.isfinite(value) for value in (load.low, load.high, battery.low, battery.high)):
            return None
        # If the latest request cannot explain this movement, retain the
        # alternative for choosing a fallback even if the next report repeats.
        alternative = self.load_if_battery_steady
        if overlap is not None and response != measured and stationary_load is not None:
            alternative = stationary_load
        elif alternative is not None:
            alternative = alternative.intersect(load)
        return _SiteLoad(load, battery, alternative)

    def commanded(self, target: float) -> _SiteLoad:
        if self.battery is None:
            return self
        requested = _PowerRange(target, target).minus(self.watts)
        return _SiteLoad(self.watts, self.battery.union(requested), self.load_if_battery_steady)

    def charge_target(self, proposed: float, charge_power: float, paired_load: PowerReport | None) -> float:
        offset = proposed - charge_power
        alternative = self.load_if_battery_steady
        if paired_load and paired_load.watts > 0 and offset > 0:
            # Retain at most the compensation already requested, subject
            # to the meter's current load bounds below.
            offset = min(offset, paired_load.watts)
        elif alternative is not None and (
            (offset > 0 and proposed - alternative.low > charge_power)
            or (offset < 0 and proposed - alternative.high < 0)
        ):
            # Reusing the compensation could overcharge or discharge under
            # the alternative load. Keep only the offset supported by the range.
            offset = 0.0
        return charge_power + self.watts.clamp(offset)


@dataclass(frozen=True)
class _GridRamp:
    """Net target and the range of superseded targets still awaiting a response."""

    target: float
    earlier: _PowerRange | None = None

    def replace(self, target: float) -> _GridRamp:
        prior = self.earlier.including(self.target) if self.earlier else _PowerRange(self.target, self.target)
        return _GridRamp(target, prior)


@dataclass(frozen=True)
class _HeldChargeRequest:
    target: float
    charge_power: float

    def adjusted(self, charge_power: float) -> float:
        # A settings edit can reduce import without inventing additional export.
        return max(min(0.0, self.target), self.target + (charge_power - self.charge_power))


def _configured_tariffs(data: Mapping[str, Any]) -> dict[str, list[str]]:
    """Represent the effective market sources and formulas in the schedule Store."""
    buy = data[CONF_EPEX_SPOT_ENTITY]
    return {
        "import": [buy, data.get(CONF_IMPORT_PRICE_FORMULA) or ""],
        "export": [
            data.get(CONF_EPEX_EXPORT_ENTITY) or buy, data.get(CONF_EXPORT_PRICE_FORMULA) or "",
        ],
    }


@dataclass(frozen=True)
class SetpointSettings:
    """User settings that can change the grid target at a given sensor reading."""

    charge_power: float
    discharge_power: float
    idle_setpoint: float
    min_grid_setpoint: float
    max_grid_setpoint: float
    pv_charge_share: float
    reduced_max_grid_feed_in: float
    feed_in_enabled: bool
    price_threshold: float
    export_source: EpexSource

    def is_reduced(self, price: float | None) -> bool:
        return self.feed_in_enabled and price is not None and price < self.price_threshold


@dataclass
class EpexPriceView:
    """Snapshot of the EPEX data extracted on a single tick.

    Built by ``_step_load_epex_view`` and consumed by the cost tracker
    and the ``ChargeControlData`` snapshot — keeps the per-tick
    arguments grouped so the pipeline method signatures stay short.
    """

    current_price: float | None
    eur_per_kwh: float | None
    attributes: dict[str, Any]
    prices_today: list[dict[str, Any]]
    prices_tomorrow: list[dict[str, Any]]
    price_reference_min: float | None = None
    price_reference_max: float | None = None
    export_eur_per_kwh: float | None = None


@dataclass
class ChargeControlData:
    """Snapshot of all computed state, exposed to sensor entities."""

    desired_action: str = ACTION_IDLE
    target_setpoint: float = 0.0
    setpoint_calculation: dict[str, float] | None = None
    charge_hours: list[dict[str, Any]] = field(default_factory=list)
    discharge_hours: list[dict[str, Any]] = field(default_factory=list)
    pv_charge_hours: list[dict[str, Any]] = field(default_factory=list)
    blocked_charging_hours: list[int] = field(default_factory=list)
    blocked_discharging_hours: list[int] = field(default_factory=list)
    fixed_plans: dict[int, dict[str, Any]] = field(default_factory=dict)
    active_fixed_plan: int | None = None
    current_price: float | None = None
    price_reference_min: float | None = None
    price_reference_max: float | None = None
    epex_attributes: dict[str, Any] = field(default_factory=dict)
    prices_today: list[dict[str, Any]] = field(default_factory=list)
    prices_tomorrow: list[dict[str, Any]] = field(default_factory=list)
    grid_feed_in_active: bool = False
    grid_feed_in_price_unavailable: bool = False
    applied_max_grid_feed_in: float | None = None
    grid_energy_cost: float | None = None
    grid_energy_revenue: float | None = None
    grid_energy_import: float | None = None
    grid_energy_export: float | None = None
    current_price_eur_per_kwh: float | None = None
    export_price_eur_per_kwh: float | None = None
    last_schedule_update: datetime | None = None
    last_cost_update: datetime | None = None
    solar_surplus_mean: float | None = None
    solar_surplus_window_samples: int = 0
    discharge_solar_only: bool = False
    discharge_blocked_by_soc: bool = False
    soc_recovery_target: float | None = None
    soc_recovery_paused_by_max_soc: bool = False
    soc_recovery_pause_reason: str | None = None


class VictronChargeControlCoordinator(DataUpdateCoordinator[ChargeControlData]):
    """Central coordinator that runs the decision engine."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=None,  # driven by events, not polling
            # HA's default debouncer coalesces requests with a 10 s cooldown
            # (first request immediate, everything else deferred to the
            # trailing edge). Because tracked entities such as the battery
            # SOC sensor keep that window hot, dashboard edits (plan bars,
            # fixed-plan chips, activation, ...) could take up to 10 s to
            # reach the entities. A short 1 s cooldown batches edit bursts
            # while keeping the UI confirmation near-instant; actuation
            # itself stays guarded by its own debounces and deadband.
            request_refresh_debouncer=Debouncer(hass, _LOGGER, cooldown=1, immediate=True),
        )

        self.decision_recorder = None
        self.forecast_coordinator = SolcastForecastCoordinator(hass, entry)

        self._gx = entry.runtime_data
        self.migration_pending = bool(entry.data.get("migration_pending"))
        self._control = self._gx.control
        self._control.ram_sent = self._ram_sent
        self._binding = entry.data.get("binding", {})
        self._recovery_enabled = self._binding.get("recovery") is True
        self._soc_recovery_offset = entry.data.get(CONF_SOC_RECOVERY_OFFSET, DEFAULT_SOC_RECOVERY_OFFSET)
        self._soc_recovery_target_offset = entry.data.get(
            CONF_SOC_RECOVERY_TARGET_OFFSET, DEFAULT_SOC_RECOVERY_TARGET_OFFSET,
        )
        self._clock_origin: datetime | None = None

        self._soc_recovery_target: float | None = None
        self._soc_recovery_pause_reason: str | None = None
        self._soc_recovery_checkpoint = _RecoveryCheckpoint()
        self._soc_recovery_dirty = False
        self._soc_observations = _SocObservations()
        self._restore_soc_at: float | None = None

        self._set_price_sources(entry.data)
        self._planned_tariffs: dict[str, list[str]] | None = None
        self._tariff_save_failed = False
        self._tariff_save_request: _TariffSaveRequest | None = None
        self._tariff_save_task: asyncio.Task[None] | None = None

        self.disable_discharge = False
        self._discharge_release_entity: str | None = None
        self.migration_hold: dict | None = None

        self._plan_store_ready = False
        self._store_load_failed = False
        self._store_load_attempt: float | None = None
        self._store_lock = asyncio.Lock()
        self._grid_consumption_entity: str | None = entry.data.get(
            CONF_GRID_CONSUMPTION_ENTITY
        ) or None
        self._grid_feed_in_energy_entity: str | None = entry.data.get(
            CONF_GRID_FEED_IN_ENERGY_ENTITY
        ) or None
        self._solar_surplus_entity: str | None = (
            entry.data.get(CONF_SOLAR_SURPLUS_ENTITY) or None
        )

        self._grid_consumer_entity: str | None = (
            entry.data.get(CONF_GRID_CONSUMER_ENTITY) or None
        )
        self._grid_consumer_enabled = False
        self._grid_consumer_offset = 0.0
        self._grid_consumer_timer: Any = None
        self._grid_consumer_unsub: Any = None
        self._grid_consumer_generation = 0
        self._grid_consumer_clear_pending = False
        self._grid_consumer_may_be_applied = False

        self._grid_power_entity: str | None = entry.data.get(CONF_GRID_POWER_ENTITY) or None
        self._grid_import_limit_enabled = False
        self.grid_import_limit_status = "disabled"
        self.estimated_charge_w: float | None = None
        self.estimated_site_load_range_w: tuple[float, float] | None = None
        self._site_grid_report: PowerReport | None = None
        self._phase_updates: set[str] = set()
        self._phase_timer: Any = None
        self._site_load: _SiteLoad | None = None
        self._paired_load: PowerReport | None = None
        self._paired_load_timer: Any = None
        self._held_charge_request: _HeldChargeRequest | None = None
        self._grid_ramp: _GridRamp | None = None
        self._pending_idle_confirmation: tuple[datetime, float | None, _PowerRange | None] | None = None
        self._grid_headroom_pause_at: datetime | None = None
        self._battery_power_control_enabled = False
        self._battery_feedback_status = "disabled"
        self._battery_feedback: tuple[float, float] | None = None
        self._battery_action: str | None = None
        self._battery_baseline: float | None = None
        self._battery_baseline_changed_at: datetime | None = None
        self._small_charge_step = False
        self._battery_last_report: datetime | None = None
        self._grid_last_report: datetime | None = None
        self._battery_next_sample: datetime | None = None

        self._battery_clear_pending = False
        self._battery_unsub: Any = None

        # --- Configurable parameters (modified by number/select/switch entities) ---
        self._control_mode: str = MODE_OFF
        self.charge_allowed: bool = True
        self.discharge_allowed: bool = True
        self.min_soc: float = DEFAULT_MIN_SOC
        self.max_soc: float = DEFAULT_MAX_SOC
        self.soc_hysteresis: float = DEFAULT_SOC_HYSTERESIS
        self._charge_blocked_by_soc: bool = False
        # Conservative startup: release each discharge latch only once
        # its recovery threshold has been observed with a valid SOC.
        self._discharge_blocked_by_soc: bool = True
        self.charge_power: float = DEFAULT_CHARGE_POWER
        self.discharge_power: float = DEFAULT_DISCHARGE_POWER
        self.idle_setpoint: float = DEFAULT_IDLE_SETPOINT
        self.min_grid_setpoint: float = DEFAULT_MIN_GRID_SETPOINT
        self.max_grid_setpoint: float = DEFAULT_MAX_GRID_SETPOINT
        self.cheapest_hours: float = DEFAULT_CHEAPEST_HOURS
        self.expensive_hours: float = DEFAULT_EXPENSIVE_HOURS
        self.charge_price_threshold: float = DEFAULT_CHARGE_PRICE_THRESHOLD
        self.discharge_price_threshold: float = DEFAULT_DISCHARGE_PRICE_THRESHOLD
        self.relative_auto_mode: bool = False
        self.setpoint_deadband: float = DEFAULT_DEADBAND
        self.pv_charge_share: float = DEFAULT_PV_CHARGE_SHARE

        # --- Grid feed-in control ---
        self.grid_feed_in_control_enabled: bool = False
        self.grid_feed_in_price_threshold: float = DEFAULT_GRID_FEED_IN_PRICE_THRESHOLD
        self.default_max_grid_feed_in: float = DEFAULT_MAX_GRID_FEED_IN
        self.reduced_max_grid_feed_in: float = DEFAULT_REDUCED_GRID_FEED_IN

        self.control_dc_coupled_feed_in: bool = False

        # --- Cost tracking from cumulative kWh meters ---
        self._last_grid_consumption_kwh: float | None = None
        self._last_grid_feed_in_kwh: float | None = None
        self._grid_energy_cost: float = 0.0
        self._grid_energy_revenue: float = 0.0
        self._grid_energy_import: float = 0.0
        self._grid_energy_export: float = 0.0
        self._last_cost_update: datetime | None = None

        # --- Solar surplus tracking (optional) ---
        self._solar_samples: deque[tuple[datetime, float]] = deque(maxlen=64)
        self._solar_surplus_mean: float | None = None
        self._discharge_solar_only: bool = True

        # --- Schedule state ---
        # Charge/discharge are date-aware: list of (date_iso, hour) tuples
        self._charge_hours: list[ScheduleSlot] = []
        self._discharge_hours: list[ScheduleSlot] = []
        self._pv_charge_hours: list[ScheduleSlot] = []
        # Blocked hours are recurring (hour-of-day only)
        self._blocked_charging_hours: list[int] = []
        self._blocked_discharging_hours: list[int] = []
        # Replan hours are recurring (hour-of-day only)
        self._replan_hours: list[int] = list(DEFAULT_REPLAN_HOURS)
        self._replan_unsub: Any = None

        # --- Fixed plans ---
        # Numbered, user-defined recurring hour-of-day patterns that are
        # merged on top of the auto-planned hours for today + tomorrow
        # while activated. ``_fixed_plan_applied_slots`` tracks every
        # UTC interval the active plan wrote (in-memory only) and
        # ``_fixed_plan_base_snapshot`` keeps the schedule state from
        # just before the last merge, so deactivating or switching plans
        # restores the pre-merge plan instead of leaving holes behind.
        self._fixed_plans: dict[int, dict[str, Any]] = {}
        self._active_fixed_plan: int | None = None
        self._fixed_plan_applied_slots: list[ScheduleSlot] = []
        self._fixed_plan_base_snapshot: tuple[
            list[ScheduleSlot], list[ScheduleSlot], list[ScheduleSlot]
        ] | None = None

        # --- Listener removal callbacks ---
        self._unsub_listeners: list[Any] = []

        # --- Last applied setpoint (for deadband) ---
        self._last_applied_setpoint: float | None = None
        self._last_setpoint_settings: SetpointSettings | None = None
        self._setpoint_write_pending = False

        self._last_ram_action: str | None = None

        self._control_lock = asyncio.Lock()

        # --- Last schedule update timestamp ---
        self._last_schedule_update: datetime | None = None

        # --- Action-change debounce ---
        # Confirm sensor-driven restarts. A new demand that changes the eligible
        # action and the first usable decision on startup take effect immediately.
        self.action_confirm_seconds: float = DEFAULT_ACTION_CONFIRM_SECONDS
        self._last_action_demand: ActionDemand | None = None
        self._last_published_action: str | None = None
        self._pending_action: str | None = None
        self._pending_action_since: datetime | None = None

        # --- Persistent plan storage ---
        # The charge/discharge/pv_charge slots and the blocked-hour lists
        # are persisted to a Home Assistant ``Store`` so they survive
        # restarts. The Store is keyed by config entry id so multiple
        # entries would not collide (today only one is allowed by the
        # config flow, but the per-entry key keeps the code future-proof).
        # ``_schedule_loaded_from_store`` tracks whether async_setup()
        # actually applied a payload from disk; it is used to keep the
        # post-load save decision sensible (no point writing back an
        # empty default state on every restart).
        self._store: Store = Store(
            hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}", atomic_writes=True
        )
        self._schedule_loaded_from_store: bool = False
        # ``_suspend_save`` blocks fire-and-forget Store writes for the
        # entire ``async_setup`` window. Without it, the three text
        # entities (``BlockedChargingHoursText``,
        # ``BlockedDischargingHoursText``, ``ReplanHoursText``) call
        # their setters from ``async_added_to_hass`` during
        # ``forward_entry_setups`` and schedule a save. The first
        # ``await`` inside ``async_setup`` then lets the event loop run
        # those pending saves — which write the (still empty) charge
        # / discharge / pv_charge slots to the Store, overwriting the
        # user's persisted plan before ``_async_load_schedule`` ever
        # gets to read it. The flag is cleared at the very end of
        # ``async_setup`` so the first real user mutation after startup
        # is persisted.
        self._controls_ready = False
        self._suspend_save: bool = True
        self._schedule_save_tasks: set[asyncio.Task[bool]] = set()

    # ------------------------------------------------------------------
    # Properties for entity access
    # ------------------------------------------------------------------

    def set_control_setting(self, attr: str, value: float | bool, context: Context | None) -> None:
        """Apply a number or switch edit before any derived schedule changes."""
        setattr(self, attr, value)
        self.record_settings(context)
        if self.control_mode == MODE_AUTO and attr in (
            "cheapest_hours", "expensive_hours", "charge_price_threshold",
            "discharge_price_threshold", "relative_auto_mode",
        ):
            self.calculate_auto_schedule()
            self.record_settings(origin="schedule")

    def recalculate_schedule(self, context: Context | None) -> None:
        """Attribute an explicit replan to the caller."""
        self.calculate_auto_schedule()
        self.record_settings(context)

    def record_settings(self, context: Context | None = None, *, origin: str | None = None) -> None:
        """Snapshot an effective edit before a subsequent dispatch or coalesced refresh."""
        if self.decision_recorder:
            self.decision_recorder.settings(context, origin)

    @property
    def control_mode(self) -> str:
        return self._control_mode

    @control_mode.setter
    def control_mode(self, mode: str) -> None:
        if mode != self._control_mode:
            self._reset_battery_feedback()
        self._control_mode = mode
        self._sample_grid_consumer()

    @property
    def grid_power_configured(self) -> bool:
        return bool(self._grid_power_entity or self._binding.get("grid_source") in ("meter", "phases"))

    @property
    def battery_power_configured(self) -> bool:
        return self._gx.battery_power_configured

    @property
    def hold_configured(self) -> bool:
        return self.gx_reading("hold").received_at is not None

    @property
    def import_configured(self) -> bool:
        return bool(self._grid_consumption_entity or self._binding.get("meter") not in (None, "none"))

    @property
    def export_configured(self) -> bool:
        return bool(self._grid_feed_in_energy_entity or self._binding.get("meter") not in (None, "none"))

    @property
    def gx_connected(self) -> bool:
        return self._gx.status is not None

    @property
    def last_gx_communication(self) -> datetime | None:
        return self._gx.last_communication

    def gx_reading(self, role: str) -> Reading:
        """Return only native observations from the current synchronized session."""
        status = self._gx.status
        if status is None:
            return MISSING
        return status.grid_power if role == "grid_power" else status.readings[role]

    def gx_report_time(self, stamp: float) -> datetime:
        # Keep identical timestamps stable across subsequent snapshots and align
        # GX monotonic time with last_reported from an optional external meter.
        if self._clock_origin is None:
            self._clock_origin = dt_util.utcnow() - timedelta(seconds=self._control.now())
        return self._clock_origin + timedelta(seconds=stamp)

    @property
    def grid_power_entity(self) -> str | None:
        return self._grid_power_entity

    @property
    def grid_import_limit_enabled(self) -> bool:
        return self._grid_import_limit_enabled

    @grid_import_limit_enabled.setter
    def grid_import_limit_enabled(self, enabled: bool) -> None:
        if self._grid_import_limit_enabled != enabled:
            previous_source = self.feedback_source
            self._grid_import_limit_enabled = enabled
            if self.feedback_source != previous_source:
                self._reset_battery_feedback()
            report = self._site_grid_report
            if (
                self._site_load is None or report is None
                or not timedelta(0) <= dt_util.utcnow() - report.reported <= MAX_POWER_REPORT_AGE
            ):
                self._reset_site_estimate()
            self._setpoint_write_pending = True

    @property
    def battery_power_control_enabled(self) -> bool:
        return self._battery_power_control_enabled

    @battery_power_control_enabled.setter
    def battery_power_control_enabled(self, enabled: bool) -> None:
        if enabled != self._battery_power_control_enabled:
            self._battery_power_control_enabled = enabled
            self._reset_battery_feedback()
        self._battery_feedback_status = "waiting" if enabled else "disabled"

    def _power_report(self, role: str) -> PowerReport | None:
        """Read signed watts and the timestamp of this report, including repeats."""
        if role == "battery_power" or not self._grid_power_entity:
            reading = self.gx_reading(role)
            if reading.value is None or reading.received_at is None:
                return None
            return PowerReport(reading.value, self.gx_report_time(reading.received_at))
        state = self.hass.states.get(self._grid_power_entity)

        if state is None or state.attributes.get("unit_of_measurement") not in ("W", "kW"):
            return None
        if not timedelta(0) <= dt_util.utcnow() - state.last_reported <= MAX_POWER_REPORT_AGE:
            return None
        try:
            power = float(state.state)
        except (ValueError, TypeError, OverflowError):
            return None
        if state.attributes["unit_of_measurement"] == "kW":
            power *= 1000
        return PowerReport(power, state.last_reported) if math.isfinite(power) else None

    @property
    def battery_power(self) -> float | None:
        report = self._power_report("battery_power")
        return report.watts if report else None

    @property
    def grid_power(self) -> float | None:
        report = self._power_report("grid_power")
        return report.watts if report else None

    def _end_phase_batch(self) -> None:
        self._phase_updates.clear()
        if self._phase_timer is not None:
            self._phase_timer()
            self._phase_timer = None

    def _batch_phase(self, path: str) -> None:
        """Bound the wait for unchanged phases from the first report of a burst."""
        if self.grid_power is None:
            self._end_phase_batch()
            return
        self._phase_updates.add(path)
        if self._phase_updates == _PHASE_PATHS:
            self._end_phase_batch()
        elif self._phase_timer is None:
            @callback
            def finish(_now: datetime) -> None:
                self._end_phase_batch()
                self.gx_tick()

            self._phase_timer = async_call_later(self.hass, _PHASE_WINDOW_SECONDS, finish)

    def _control_grid_report(self) -> PowerReport | None:
        """Keep partial phase sums out of both the load model and feedback pair."""
        report = self._power_report("grid_power")
        if self._phase_updates and self.grid_import_limit_enabled and report:
            previous = self._site_grid_report
            if self.grid_import_limit_status == "grid_meter_unavailable":
                return None
            if previous and timedelta() <= dt_util.utcnow() - previous.reported <= MAX_POWER_REPORT_AGE:
                return previous
            return None
        return report

    def _set_paired_load(self, load: PowerReport | None) -> None:
        """Reconsider temporary compensation even if both meters go quiet."""
        if load == self._paired_load:
            return
        if self._paired_load_timer is not None:
            self._paired_load_timer()
            self._paired_load_timer = None
        self._paired_load = load
        if load is None:
            return

        @callback
        def expire(_now: datetime) -> None:
            if self._paired_load is load:
                self._paired_load_timer = None
                self.gx_tick()

        # The exact pairing boundary is inclusive.
        remaining = load.reported + _MAX_GRID_BATTERY_SKEW - dt_util.utcnow()
        self._paired_load_timer = async_call_later(self.hass, max(0, remaining.total_seconds()) + 0.001, expire)

    def _reset_site_estimate(self) -> None:
        self._site_grid_report = None
        self._site_load = None
        self._set_paired_load(None)
        self._held_charge_request = None
        self._grid_ramp = None

    @property
    def _ram_write_uncertain(self) -> bool:
        command = self._control.commands.latest.get("ram")
        return command is not None and command.failed

    def _meter_ram_command(self) -> float | None:
        """Track an issued request until superseded by a fresh report."""
        reading = self.gx_reading("ram")
        command = self._control.commands.latest.get("ram")
        if command and command.sent_at is not None and (
            reading.received_at is None or reading.received_at <= command.sent_at
        ):
            return None if command.failed else command.value
        if reading.state == "inactive" and self._last_ram_action == ACTION_IDLE:
            return self.gx_reading("permanent").value
        return reading.value

    def _idle_site_baseline(self, command: float | None, report: PowerReport) -> bool:
        """Check whether an idle report can seed the site load estimate."""
        if self._ram_write_uncertain or command is None:
            return False
        if command != 0 and (
            self._last_ram_action != ACTION_IDLE or command != self._last_applied_setpoint
        ):
            return False
        if self._pending_idle_confirmation is not None:
            changed_at, before, prior_idle_ramp = self._pending_idle_confirmation
            crossed_idle = before is not None and (
                before < command < report.watts or before > command > report.watts
            )
            outside_idle_ramp = prior_idle_ramp is not None and prior_idle_ramp.clamp(report.watts) != report.watts
            if report.reported <= changed_at or not (report.watts == command or crossed_idle or outside_idle_ramp):
                return False
            self._pending_idle_confirmation = None
        # Matching the idle target can confirm a transition without identifying the site load.
        return report.watts != command or (command == 0 and self._grid_headroom_pause_at is None)

    def _settled_idle_meter(
        self, command: float | None, report: PowerReport, prior: PowerReport | None,
    ) -> bool:
        """Recognize stable import that the inverter is not regulating to its idle target."""
        changed_at = self._grid_headroom_pause_at
        confirmation = self._pending_idle_confirmation
        if changed_at is None and (confirmation is None or command == 0 or self._site_load is not None):
            return False
        if (
            command is None or self._ram_write_uncertain
            or self._last_ram_action != ACTION_IDLE or command != self._last_applied_setpoint
        ):
            return False
        before = None
        if confirmation is not None:
            written_at, before, _ = confirmation
            changed_at = max(changed_at, written_at) if changed_at is not None else written_at
        if changed_at is None:
            return False
        if prior is not None and prior.reported > changed_at:
            before = prior.watts
        return (
            report.reported >= changed_at + timedelta(seconds=RAM_REFRESH_SECONDS)
            and report.watts == before and report.watts != command
            and report.watts < self.max_grid_setpoint
        )

    def _prior_charge_request(self, command: float | None) -> _HeldChargeRequest | None:
        """Continue an established positive charge request when the load is unknown."""
        previous_action = self._last_ram_action if command == self._last_applied_setpoint else None

        issued = self._control.commands.latest.get("ram")
        if issued and issued.failed and issued.value == command and self._ram_action == ACTION_IDLE:
            return None
        if command is not None and command > 0 and previous_action == ACTION_CHARGE:
            return _HeldChargeRequest(command, self.charge_power)
        return None

    def _updated_site_load(
        self, site: _SiteLoad, previous: float, measured: float, target: float,
    ) -> _SiteLoad | None:
        """Subtract the inverter response that is consistent with the commanded net target."""
        targets = _PowerRange(target, target)
        response = targets.including(previous).clamp(measured)
        earlier = self._grid_ramp.earlier if self._grid_ramp else None
        ambiguous = site.battery is not None
        latest_only = earlier is None
        if earlier is not None:
            targets = earlier.including(target)
            earlier_response = earlier.including(previous).clamp(measured)
            latest_only = response == measured and earlier_response != measured
            ambiguous |= measured != previous and not latest_only
        if latest_only:
            # Only the latest target can explain this much inverter motion.
            self._grid_ramp = None if response == target else _GridRamp(target)
        if ambiguous:
            updated = site.observe_ramp(previous, measured, response, targets)
            if updated is not None:
                return updated
        else:
            battery_w = response - site.watts.low
            estimate = measured - battery_w
            if math.isfinite(estimate):
                return _SiteLoad.estimated(estimate)
        self._grid_ramp = None
        self._held_charge_request = self._prior_charge_request(target)
        return None

    def _sample_site_load(self, command: float | None) -> PowerReport | None:
        """Estimate changes in site load after accounting for the inverter response."""
        report = self._control_grid_report()
        prior = self._site_grid_report
        divergent_command = (
            command is not None and self._last_applied_setpoint is not None
            and command != self._last_applied_setpoint
        )
        issued = self._control.commands.latest.get("ram")
        uncertain = issued and issued.failed and issued.value != self._last_applied_setpoint
        if divergent_command or uncertain or (command is None and report != prior):
            self._reset_site_estimate()
            prior = None
        # Keep a trustworthy observation through an outage. The site meter can
        # return before the inverter has finished moving to the idle target.
        if report is None or report == prior:
            return report
        self._site_grid_report = report
        if self._settled_idle_meter(command, report, prior):
            self._site_load = _SiteLoad.estimated(report.watts)
            self._grid_ramp = None
            self._pending_idle_confirmation = None
            return report
        if self._site_load is None:
            if (
                self._held_charge_request is None and not divergent_command
                and self._idle_site_baseline(command, report)
            ):
                self._site_load = _SiteLoad.estimated(report.watts)
            elif prior is None:
                self._held_charge_request = self._prior_charge_request(command)
        elif prior is not None and command is not None:
            self._site_load = self._updated_site_load(self._site_load, prior.watts, report.watts, command)
        return report

    def _record_site_command(
        self, previous: float | None, target: float, action: str,
        applied: bool | None, *, tracking: bool, charge_power: float,
    ) -> None:
        """Advance the meter model only across observable actuator history."""
        if not tracking:
            # Turning the switch off can leave the same physical command in effect.
            if previous != self._last_applied_setpoint or (applied is not None and target != previous):
                self._reset_site_estimate()
            return
        if applied is False:
            if target != previous:
                self._reset_site_estimate()
            return
        if applied is None and target != previous:
            return
        had_estimate = self._site_load is not None
        if action not in (ACTION_CHARGE, ACTION_IDLE) and not had_estimate:
            return
        # Reports received during the service belong to the preceding net target.
        self._sample_site_load(previous)
        if action != ACTION_CHARGE:
            self._held_charge_request = None
        elif had_estimate and (self._site_load is not None or self._held_charge_request is not None):
            # Pair this bounded RAM target with the setting used to request it.
            # A new edit can coincide with a delayed meter report or a service call.
            self._held_charge_request = _HeldChargeRequest(target, charge_power)
        if self._site_load is not None and target != previous:
            self._grid_ramp = self._grid_ramp.replace(target) if self._grid_ramp else _GridRamp(target)
            self._site_load = self._site_load.commanded(target)

    @property
    def _current_grid_pair(self) -> tuple[float, float] | None:
        """Only apply a charging correction paired with the current grid sample."""
        if (
            self._battery_feedback is not None and self._site_grid_report is not None
            and self._site_grid_report == self._control_grid_report()
            and self._grid_last_report == self._site_grid_report.reported
            and self._battery_feedback[0] == self._site_grid_report.watts
        ):
            return self._battery_feedback
        return None

    @property
    def _grid_charge_paused(self) -> bool:
        return self.grid_import_limit_status in ("grid_meter_unavailable", "import_limit_reached")

    def _update_grid_import_limit(self, action: str) -> None:
        self.estimated_charge_w = None
        self.estimated_site_load_range_w = None
        if not self.grid_import_limit_enabled or action != ACTION_CHARGE:
            self._set_paired_load(None)
            self._grid_headroom_pause_at = None
            self.grid_import_limit_status = "inactive" if self.grid_import_limit_enabled else "disabled"
            if self.grid_import_limit_enabled and (action == ACTION_IDLE or self._site_load is not None):
                # The same meter and RAM target also describe inverter motion between charges.
                self._sample_site_load(self._meter_ram_command())
            elif self.grid_import_limit_enabled or self._site_load is None:
                self._reset_site_estimate()
            return

        report = self._sample_site_load(self._meter_ram_command())
        if report is None:
            self._set_paired_load(None)
            self.estimated_charge_w = 0.0
            self.grid_import_limit_status = "grid_meter_unavailable"
            return
        ceiling = self.max_grid_setpoint
        partial = self.grid_power if self._phase_updates else None
        if partial is not None:
            # A mixed sum can justify an immediate pause, never its release.
            # Check the rise with battery power held steady.
            site = self._site_load
            if self._grid_charge_paused or (partial >= ceiling and (
                site is None or site.watts.low + partial - report.watts >= ceiling
            )):
                self._set_paired_load(None)
                self.estimated_charge_w = 0.0
                self.grid_import_limit_status = "import_limit_reached"
                return
        load = self._paired_load
        if (pair := self._current_grid_pair) and self._battery_last_report is not None:
            grid_w, battery_w = pair
            self._site_load = _SiteLoad.estimated(grid_w - battery_w)
            load = PowerReport(grid_w - battery_w, min(report.reported, self._battery_last_report))
        if load and (
            report.watts >= self.max_grid_setpoint or self._ram_write_uncertain
            or not timedelta() <= dt_util.utcnow() - load.reported <= _MAX_GRID_BATTERY_SKEW
            or self.battery_power is None
        ):
            load = None
        self._set_paired_load(load)
        was_paused = self._grid_charge_paused or self._grid_headroom_pause_at is not None
        site = self._site_load
        if site is None:
            # At the ceiling, a returning meter alone cannot establish headroom.
            no_headroom = report.watts > ceiling or (was_paused and report.watts == ceiling)
            if no_headroom and self._grid_headroom_pause_at is None:
                self._grid_headroom_pause_at = dt_util.utcnow()
            if self._grid_headroom_pause_at is not None:
                self.estimated_charge_w = 0.0
                self.grid_import_limit_status = "import_limit_reached"
            else:
                self.grid_import_limit_status = "battery_contribution_unknown"
            return
        headroom = ceiling - site.watts.low
        if site.battery is not None:
            self.estimated_site_load_range_w = (site.watts.low, site.watts.high)
            if was_paused and site.watts.high >= ceiling:
                # Falling import during the idle transition can be the inverter response alone.
                headroom = 0.0
            elif headroom > 0 and (
                site.watts.low != site.watts.high or headroom > self.charge_power
            ):
                self._grid_headroom_pause_at = None
                self.grid_import_limit_status = "battery_contribution_unknown"
                return
        self.estimated_charge_w = max(0.0, min(self.charge_power, headroom))
        if headroom <= 0:
            if self._grid_headroom_pause_at is None:
                self._grid_headroom_pause_at = dt_util.utcnow()
            self.grid_import_limit_status = "import_limit_reached"
        else:
            self._grid_headroom_pause_at = None
            limited = headroom < self.charge_power or site.battery is not None
            self.grid_import_limit_status = "limited" if limited else "active"

    @property
    def feedback_source(self) -> str | None:
        if self._battery_action is None:
            return None
        if self.grid_power_configured and (
            (self._battery_action == ACTION_CHARGE and (
                self.grid_import_limit_enabled or self.control_mode == MODE_FORCE_CHARGE
            ))
            or (self.control_mode == MODE_FORCE_DISCHARGE and self._battery_action == ACTION_DISCHARGE)
        ):
            return "grid_and_battery"
        return "battery_only"

    @property
    def feedback_reports(self) -> tuple[PowerReport | None, PowerReport | None]:
        """Last accepted battery and optional meter reports, independent of newer inputs."""
        if self._battery_feedback is None:
            return None, None
        grid, battery = self._battery_feedback
        return (
            PowerReport(battery, self._battery_last_report),
            PowerReport(grid, self._grid_last_report) if self._grid_last_report else None,
        )

    @property
    def battery_feedback_status(self) -> str:
        if (
            self.grid_import_limit_enabled and self._battery_action == ACTION_CHARGE
            and self._battery_feedback_status == "active" and not self._current_grid_pair
        ):
            return "waiting"
        return self._battery_feedback_status

    @callback
    def _reset_battery_feedback(self) -> None:
        """Discard sampled corrections and fence writes already in progress."""
        self._battery_clear_pending |= self._battery_feedback is not None

        self._battery_feedback = None
        self._set_paired_load(None)
        self._battery_action = None
        self._battery_baseline = None
        self._battery_baseline_changed_at = None
        self._small_charge_step = False
        self._battery_last_report = None
        self._grid_last_report = None
        self._battery_next_sample = None

    def _sample_battery_feedback(self, action: str) -> None:
        eligible = self.battery_power_control_enabled and self.control_mode != MODE_OFF and (
            action == ACTION_CHARGE
            or (action == ACTION_DISCHARGE and not self._discharge_solar_only)
        )
        context = action if eligible else None
        if context != self._battery_action or self._control.waiting_for_idle:
            self._reset_battery_feedback()
            self._battery_action = context
        if not eligible:
            self._battery_feedback_status = "inactive" if self.battery_power_control_enabled else "disabled"
            return
        battery = self._power_report("battery_power")
        paired = self.feedback_source == "grid_and_battery"
        if paired and self._phase_updates and battery and self.grid_power is not None:
            # A battery update inside the burst belongs with the completed sum.
            return
        grid = self._control_grid_report() if paired else None
        if battery is None or (paired and (
            grid is None
            or abs(grid.reported - battery.reported) > _MAX_GRID_BATTERY_SKEW
        )):
            self._fall_back_battery_feedback()
            return
        self._battery_feedback_status = "active" if self._battery_feedback is not None else "waiting"
        changed_at = self._battery_baseline_changed_at
        if self._battery_baseline is None or changed_at is None or self._battery_clear_pending:
            return
        readings = (grid.watts if grid else self._battery_baseline, battery.watts)
        desired = self.charge_power if action == ACTION_CHARGE else -self.discharge_power
        if battery_feedback_w(desired, readings) is None:
            self._fall_back_battery_feedback()
            return
        now = dt_util.utcnow()
        new_reports = battery.newer_than(self._battery_last_report) and (
            grid is None or grid.newer_than(self._grid_last_report)
        )
        earliest = min(battery.reported, grid.reported) if grid else battery.reported
        settled_at = changed_at + timedelta(seconds=RAM_REFRESH_SECONDS)
        if grid and new_reports:
            latest = max(battery.reported, grid.reported)
            # Reports can span a changed write even when both precede its settling deadline.
            if earliest != latest and (
                earliest <= changed_at <= latest or earliest < settled_at <= latest
            ):
                # Discard the split pair. With a recent load estimate the
                # meter already owns the target, so no forced rewrite is due.
                self._fall_back_battery_feedback(force_clear=self._paired_load is None)
                return
        if (
            self._ram_write_uncertain
            or not new_reports or earliest < settled_at
            or (self._battery_next_sample is not None and now < self._battery_next_sample)
        ):
            # A setting edit can invalidate a previously usable correction between pairs.
            if (
                self._battery_feedback is not None
                and battery_feedback_w(desired, self._battery_feedback) is None
            ):
                self._fall_back_battery_feedback()
                return
            # A failed write may pin an older correction while both sensors keep reporting.
            if self._grid_last_report is not None and self._battery_last_report is not None:
                oldest = min(self._grid_last_report, self._battery_last_report)
                if now - oldest > MAX_POWER_REPORT_AGE:
                    self._fall_back_battery_feedback()
            return
        self._battery_feedback = readings
        self._battery_last_report = battery.reported
        self._grid_last_report = grid.reported if grid else None
        self._battery_next_sample = now + timedelta(seconds=RAM_REFRESH_SECONDS)
        self._battery_feedback_status = "active"

    def _fall_back_battery_feedback(self, *, force_clear: bool = True) -> None:
        if self._battery_feedback_status == "fallback":
            return
        if self.feedback_source == "grid_and_battery":
            # Keep the last write's settling deadline and the consumed timestamps.
            # A staggered report can complete a pair while open-loop power is unchanged.
            self._battery_clear_pending |= force_clear and self._battery_feedback is not None

            self._battery_feedback = None
        else:
            action = self._battery_action
            self._reset_battery_feedback()
            self._battery_action = action
        self._battery_feedback_status = "fallback"

    @callback
    def _listen_battery_power(self) -> None:
        if self._battery_unsub is not None:
            self._battery_unsub()
            self._battery_unsub = None
        entities = [self._grid_power_entity] if self._grid_power_entity else []
        if not entities or self._shutdown_requested:
            return

        @callback
        def _changed(_event: Any) -> None:
            # An enabled site limit evaluates charge headroom on the meter event.
            limited_charge = self.grid_import_limit_enabled and self._last_published_action == ACTION_CHARGE
            invalid_feedback = self.battery_power_control_enabled and (
                self.battery_power is None
                or (self.feedback_source == "grid_and_battery" and self.grid_power is None)
            )
            if invalid_feedback:
                self._fall_back_battery_feedback()
            if invalid_feedback or limited_charge:
                self.gx_tick()
                self.hass.async_create_task(self._control.flush())
                return
            self.async_update_listeners()

        self._battery_unsub = async_track_state_change_event(self.hass, entities, _changed)

    @property
    def grid_consumer_entity(self) -> str | None:
        return self._grid_consumer_entity

    @property
    def grid_consumer_enabled(self) -> bool:
        return self._grid_consumer_enabled

    @grid_consumer_enabled.setter
    def grid_consumer_enabled(self, enabled: bool) -> None:
        self._grid_consumer_enabled = enabled and self._grid_consumer_entity is not None
        self._sample_grid_consumer()

    @property
    def grid_consumer_power(self) -> float | None:
        """Read finite, nonnegative consumer power in watts."""
        if self._grid_consumer_entity is None:
            return None
        state = self.hass.states.get(self._grid_consumer_entity)
        if state is None:
            return None
        unit = state.attributes.get("unit_of_measurement")
        if unit not in ("W", "kW"):
            return None
        try:
            power = float(state.state)
        except (ValueError, TypeError, OverflowError):
            return None
        if unit == "kW":
            power *= 1000
        return max(0.0, power) if math.isfinite(power) else None

    @property
    def grid_consumer_offset(self) -> float:
        return self._grid_consumer_offset

    def _grid_consumer_requested_offset(self) -> float | None:
        """Request only the load not covered by instantaneous solar watts."""
        power = self.grid_consumer_power
        if power is None or self._solar_surplus_entity is None:
            return power
        state = self.hass.states.get(self._solar_surplus_entity)
        if state is None or state.attributes.get("unit_of_measurement") != "W":
            return power
        try:
            surplus = float(state.state)
        except (ValueError, TypeError, OverflowError):
            return power
        return max(0.0, power - max(0.0, surplus)) if math.isfinite(surplus) else power

    @callback
    def _clear_grid_consumer_offset(self) -> None:
        """Invalidate pending callbacks and retain forced clearing until written."""
        if self._grid_consumer_timer is None and not self._grid_consumer_may_be_applied:
            return
        self._grid_consumer_generation += 1
        if self._grid_consumer_timer is not None:
            self._grid_consumer_timer()
            self._grid_consumer_timer = None
        # Accepting zero can leave the previous device offset inside the deadband.
        if self._grid_consumer_may_be_applied:
            self._grid_consumer_clear_pending = True
            self._grid_consumer_may_be_applied = False
        self._grid_consumer_offset = 0.0

    @callback
    def _sample_grid_consumer(self) -> None:
        """Batch only the load offset, with a fixed deadline from the first change."""
        if not self._controls_ready:
            return
        power = self._grid_consumer_requested_offset()
        if (
            self._shutdown_requested
            or not self.grid_consumer_enabled
            or self.control_mode == MODE_OFF
            or power is None
        ):
            self._clear_grid_consumer_offset()
            return
        if power == self._grid_consumer_offset or self._grid_consumer_timer is not None:
            return
        generation = self._grid_consumer_generation

        @callback
        def _accept_latest(_now: datetime) -> None:
            if generation != self._grid_consumer_generation or self._shutdown_requested:
                return
            self._grid_consumer_timer = None
            self._grid_consumer_generation += 1
            latest = self._grid_consumer_requested_offset()
            if not self.grid_consumer_enabled or self.control_mode == MODE_OFF or latest is None:
                self._clear_grid_consumer_offset()
            else:
                self._grid_consumer_offset = latest
                self._grid_consumer_may_be_applied |= latest > 0
            self.hass.async_create_task(self.async_request_refresh())

        self._grid_consumer_timer = async_call_later(self.hass, 5, _accept_latest)

    @callback
    def _listen_grid_consumer(self) -> None:
        if self._grid_consumer_unsub is not None:
            self._grid_consumer_unsub()
            self._grid_consumer_unsub = None
        if self._grid_consumer_entity is None or self._shutdown_requested:
            return

        @callback
        def _changed(_event: Any) -> None:
            self._sample_grid_consumer()
            self.async_update_listeners()
            if self._grid_consumer_clear_pending:
                self.hass.async_create_task(self.async_request_refresh())

        entities = [self._grid_consumer_entity]
        if self._solar_surplus_entity is not None:
            entities.append(self._solar_surplus_entity)
        self._grid_consumer_unsub = async_track_state_change_event(
            self.hass, entities, _changed
        )

    @property
    def epex_spot_entity(self) -> str:
        return self._import_source.entity_id

    @property
    def price_formula_configured(self) -> bool:
        return bool(self._import_source.formula.strip() or self._export_source.formula.strip())

    @property
    def grid_consumption_entity(self) -> str | None:
        return self._grid_consumption_entity

    @property
    def grid_feed_in_energy_entity(self) -> str | None:
        return self._grid_feed_in_energy_entity

    @property
    def solar_surplus_entity(self) -> str | None:
        return self._solar_surplus_entity

    @property
    def grid_energy_cost(self) -> float | None:
        if not (self.import_configured or self.export_configured):
            return None
        return self._grid_energy_cost

    @property
    def grid_energy_revenue(self) -> float | None:
        if not (self.import_configured or self.export_configured):
            return None
        return self._grid_energy_revenue

    @property
    def grid_energy_import(self) -> float | None:
        if not (self.import_configured or self.export_configured):
            return None
        return self._grid_energy_import

    @property
    def grid_energy_export(self) -> float | None:
        if not (self.import_configured or self.export_configured):
            return None
        return self._grid_energy_export

    @property
    def last_grid_consumption_kwh(self) -> float | None:
        return self._last_grid_consumption_kwh

    @property
    def last_grid_feed_in_kwh(self) -> float | None:
        return self._last_grid_feed_in_kwh

    @property
    def last_cost_update(self) -> datetime | None:
        return self._last_cost_update

    @property
    def last_energy_update(self) -> datetime | None:
        return self._last_cost_update

    def update_entity_references(self, data: dict[str, Any]) -> None:
        """Update entity references from config entry data."""
        grid_entity = data.get(CONF_GRID_POWER_ENTITY) or None
        grid_changed = grid_entity != self._grid_power_entity
        if grid_changed:
            self._end_phase_batch()
            self._reset_site_estimate()
            self._reset_battery_feedback()
            self._grid_power_entity = grid_entity
            self._listen_battery_power()
        self._set_price_sources(data)

        self._grid_consumption_entity = data.get(CONF_GRID_CONSUMPTION_ENTITY) or None
        self._grid_feed_in_energy_entity = (
            data.get(CONF_GRID_FEED_IN_ENERGY_ENTITY) or None
        )
        solar_entity = data.get(CONF_SOLAR_SURPLUS_ENTITY) or None

        consumer_entity = data.get(CONF_GRID_CONSUMER_ENTITY) or None
        if (
            consumer_entity != self._grid_consumer_entity
            or solar_entity != self._solar_surplus_entity
        ):
            self._clear_grid_consumer_offset()
            self._grid_consumer_entity = consumer_entity
            self._solar_surplus_entity = solar_entity
            if consumer_entity is None:
                self._grid_consumer_enabled = False
            self._listen_grid_consumer()
            self._sample_grid_consumer()
            self.hass.async_create_task(self.async_request_refresh())

        if grid_changed:
            self.hass.async_create_task(self.async_request_refresh())

    def restore_cost_state(
        self,
        tracker: str,
        total: float | None,
        last_update: datetime | None = None,
        last_grid_consumption_kwh: float | None = None,
        last_grid_feed_in_kwh: float | None = None,
    ) -> None:
        """Restore persisted cumulative cost tracker state."""
        if tracker == "grid_cost":
            if total is not None:
                self._grid_energy_cost = total
        elif tracker == "grid_revenue":
            if total is not None:
                self._grid_energy_revenue = total

        if last_grid_consumption_kwh is not None:
            self._last_grid_consumption_kwh = last_grid_consumption_kwh

        if last_grid_feed_in_kwh is not None:
            self._last_grid_feed_in_kwh = last_grid_feed_in_kwh

        if last_update is not None and (
            self._last_cost_update is None or last_update > self._last_cost_update
        ):
            self._last_cost_update = last_update

    def restore_energy_state(
        self,
        tracker: str,
        total: float | None,
        last_update: datetime | None = None,
        last_grid_consumption_kwh: float | None = None,
        last_grid_feed_in_kwh: float | None = None,
    ) -> None:
        """Restore persisted cumulative energy (kWh) tracker state."""
        if tracker == "grid_import":
            if total is not None:
                self._grid_energy_import = total
        elif tracker == "grid_export":
            if total is not None:
                self._grid_energy_export = total

        if last_grid_consumption_kwh is not None:
            self._last_grid_consumption_kwh = last_grid_consumption_kwh

        if last_grid_feed_in_kwh is not None:
            self._last_grid_feed_in_kwh = last_grid_feed_in_kwh

        if last_update is not None and (
            self._last_cost_update is None or last_update > self._last_cost_update
        ):
            self._last_cost_update = last_update

    @property
    def charge_hours(self) -> list[ScheduleSlot]:
        return list(self._charge_hours)

    @property
    def discharge_hours(self) -> list[ScheduleSlot]:
        return list(self._discharge_hours)

    @property
    def pv_charge_hours(self) -> list[ScheduleSlot]:
        return list(self._pv_charge_hours)

    @property
    def blocked_charging_hours(self) -> list[int]:
        return list(self._blocked_charging_hours)

    @property
    def blocked_discharging_hours(self) -> list[int]:
        return list(self._blocked_discharging_hours)

    @property
    def replan_hours(self) -> list[int]:
        return list(self._replan_hours)

    @property
    def fixed_plans(self) -> dict[int, dict[str, Any]]:
        return {plan: normalize_fixed_plan(data) for plan, data in self._fixed_plans.items()}

    @property
    def active_fixed_plan(self) -> int | None:
        return self._active_fixed_plan

    # ------------------------------------------------------------------
    # Schedule management
    # ------------------------------------------------------------------

    @staticmethod
    def _sort_slots(slots: list[ScheduleSlot]) -> list[ScheduleSlot]:
        """Sort schedule intervals by their UTC bounds."""
        return sort_slots(slots)

    @staticmethod
    def _valid_slot(date_str: str, hour: int) -> bool:
        """Validate a schedule slot."""
        return valid_slot(date_str, hour)

    def _today_str(self) -> str:
        """Get today's date as ISO string."""
        return schedule_today_str()

    def _clean_expired_slots(self) -> None:
        """Remove schedule slots that are in the past."""
        self._charge_hours, self._discharge_hours, self._pv_charge_hours = clean_expired_slots(
            self._charge_hours, self._discharge_hours, self._pv_charge_hours
        )

    def _schedule_edited(self, context: Context | None) -> None:
        """Capture the effective edit before scheduling a refresh."""
        self.record_settings(context)
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def set_charge_hours(self, slots: list[ScheduleSlot], *, context: Context | None = None) -> None:
        """Set charge hours (date-aware) and trigger update."""
        self._charge_hours = set_charge_slots(slots)
        if self._fixed_plan_base_snapshot is not None:
            self._fixed_plan_base_snapshot = (
                list(self._charge_hours), *self._fixed_plan_base_snapshot[1:]
            )
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def set_discharge_hours(self, slots: list[ScheduleSlot], *, context: Context | None = None) -> None:
        """Set discharge hours (date-aware) and trigger update."""
        self._discharge_hours = set_discharge_slots(slots)
        if self._fixed_plan_base_snapshot is not None:
            self._fixed_plan_base_snapshot = (
                self._fixed_plan_base_snapshot[0], list(self._discharge_hours),
                self._fixed_plan_base_snapshot[2],
            )
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def set_blocked_charging_hours(self, hours: list[int], *, context: Context | None = None) -> None:
        """Set blocked charging hours (recurring daily) and trigger update."""
        self._blocked_charging_hours = normalize_blocked_hours(hours)
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def set_blocked_discharging_hours(self, hours: list[int], *, context: Context | None = None) -> None:
        """Set blocked discharging hours (recurring daily) and trigger update."""
        self._blocked_discharging_hours = normalize_blocked_hours(hours)
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def set_replan_hours(self, hours: list[int], *, context: Context | None = None) -> None:
        """Set replan hours (recurring daily) and (re)install the time listener.

        Empty list disables automatic replanning. Triggers a refresh so the
        text entity state stays in sync.
        """
        normalized = normalize_blocked_hours(hours)
        if normalized == self._replan_hours:
            return
        self._replan_hours = normalized
        self._install_replan_listener()
        if not normalized:
            _LOGGER.warning(
                "Replan hours set to empty — automatic replanning disabled. "
                "Use the 'calculate_schedule' service or the Recalculate button."
            )
        else:
            _LOGGER.info("Replan hours updated to %s", normalized)
        self._schedule_edited(context)

    # ------------------------------------------------------------------
    # Fixed plans
    #
    # Fixed plans are numbered, recurring hour-of-day patterns
    # (charge / discharge / pv_charge) the user defines once and can
    # activate at any time. While a plan is active its hours are merged
    # into the regular charge/discharge/pv_charge slot lists for
    # today + tomorrow after every planning step: fixed hours extend the
    # auto plan and win over it in the same hour (one action per hour).
    #
    # Retraction bookkeeping (in-memory only):
    #   _fixed_plan_applied_slots — every UTC interval the last merge
    #     wrote, used as a fallback to strip the merge again.
    #   _fixed_plan_base_snapshot — the three slot lists from just
    #     before the last merge, restored wholesale when the influence
    #     of the active plan is undone (deactivate / switch / edit).
    # ------------------------------------------------------------------

    @staticmethod
    def _empty_fixed_plan() -> dict[str, Any]:
        return {
            "charge_hours": [],
            "discharge_hours": [],
            "pv_charge_hours": [],
            "name": "",
        }

    def set_fixed_plan_hour(self, plan: int, hour: int, action: str, *, context: Context | None = None) -> None:
        """Set one hour of a fixed plan to an action (creating the plan if needed).

        ``action`` is one of charge, pv_charge, discharge or idle; an hour
        can only hold one action, so setting a new action clears it from
        the other buckets.

        Editing a plan never re-plans on its own: the schedule lists keep
        the previously merged hours until the next replan hour or
        Recalculate click re-applies the plan.
        """
        if not (1 <= plan <= MAX_FIXED_PLANS):
            _LOGGER.warning("Fixed plan number out of range: %s", plan)
            return
        if not (0 <= hour <= 23):
            return
        if action not in (ACTION_IDLE, ACTION_CHARGE, ACTION_PV_CHARGE, ACTION_DISCHARGE):
            _LOGGER.warning("Unsupported fixed-plan action: %s", action)
            return
        if plan not in self._fixed_plans:
            self._fixed_plans[plan] = self._empty_fixed_plan()
        plan_data = self._fixed_plans[plan]
        for key in ("charge_hours", "discharge_hours", "pv_charge_hours"):
            plan_data[key] = [h for h in plan_data[key] if h != hour]
        if action == ACTION_CHARGE:
            plan_data["charge_hours"] = sorted(plan_data["charge_hours"] + [hour])
        elif action == ACTION_PV_CHARGE:
            plan_data["pv_charge_hours"] = sorted(plan_data["pv_charge_hours"] + [hour])
        elif action == ACTION_DISCHARGE:
            plan_data["discharge_hours"] = sorted(plan_data["discharge_hours"] + [hour])
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def set_fixed_plan_name(self, plan: int, name: str, *, context: Context | None = None) -> None:
        """Set (or clear) a fixed plan's display name, creating the plan if needed.

        The name is purely cosmetic (tab chip and detail view); it never
        re-plans. An empty name clears the display name so the chip falls
        back to the plan number.
        """
        if not (1 <= plan <= MAX_FIXED_PLANS):
            _LOGGER.warning("Fixed plan number out of range: %s", plan)
            return
        if plan not in self._fixed_plans:
            self._fixed_plans[plan] = self._empty_fixed_plan()
        self._fixed_plans[plan]["name"] = normalize_fixed_plan_name(name)
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def add_fixed_plan(self, *, context: Context | None = None) -> int | None:
        """Create a new empty fixed plan and return its number (None at cap)."""
        if len(self._fixed_plans) >= MAX_FIXED_PLANS:
            _LOGGER.warning("Fixed plan cap of %d reached", MAX_FIXED_PLANS)
            return None
        for number in range(1, MAX_FIXED_PLANS + 1):
            if number not in self._fixed_plans:
                self._fixed_plans[number] = self._empty_fixed_plan()
                self._schedule_edited(context)
                return number
        return None

    def remove_fixed_plan(self, plan: int, *, context: Context | None = None) -> None:
        """Delete a fixed plan; deactivates it first when it was active."""
        if plan not in self._fixed_plans:
            return
        if self._active_fixed_plan == plan:
            self._active_fixed_plan = None
            self._retract_fixed_plan()
            if self.control_mode == MODE_AUTO:
                self.calculate_auto_schedule()
        del self._fixed_plans[plan]
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def set_active_fixed_plan(self, plan: int | None, *, context: Context | None = None) -> None:
        """Activate one fixed plan, or deactivate when ``plan`` is None."""
        if plan is not None and plan not in self._fixed_plans:
            _LOGGER.warning("Cannot activate unknown fixed plan: %s", plan)
            return
        if plan == self._active_fixed_plan:
            return
        self._active_fixed_plan = plan
        if plan is None:
            self._retract_fixed_plan()
            if self.control_mode == MODE_AUTO:
                self.calculate_auto_schedule()
        else:
            self._apply_fixed_plan()
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def _drop_applied_fixed_slots(self) -> None:
        """Remove the slots written by the last fixed-plan merge from the lists."""
        if not self._fixed_plan_applied_slots:
            return
        applied = set(self._fixed_plan_applied_slots)
        self._charge_hours = [s for s in self._charge_hours if s not in applied]
        self._discharge_hours = [s for s in self._discharge_hours if s not in applied]
        self._pv_charge_hours = [s for s in self._pv_charge_hours if s not in applied]
        self._fixed_plan_applied_slots = []

    def _retract_fixed_plan(self) -> None:
        """Undo the current fixed plan's influence on the schedule lists.

        Restores the pre-merge snapshot when available (it also brings
        back auto hours the merge had overwritten in its slots); falls
        back to stripping the tracked applied slots when no snapshot
        exists (e.g. right after a restart before the first merge).
        """
        if self._fixed_plan_base_snapshot is not None:
            (
                self._charge_hours,
                self._discharge_hours,
                self._pv_charge_hours,
            ) = (
                list(self._fixed_plan_base_snapshot[0]),
                list(self._fixed_plan_base_snapshot[1]),
                list(self._fixed_plan_base_snapshot[2]),
            )
        else:
            self._drop_applied_fixed_slots()
        self._fixed_plan_applied_slots = []
        self._fixed_plan_base_snapshot = None

    def _apply_fixed_plan(self, *, reset_base: bool = False) -> None:
        """Merge the active fixed plan into the schedule lists (today + tomorrow).

        Called after every planning step and whenever the active plan is
        edited. ``reset_base`` discards the previous merge instead of
        restoring its base snapshot — used where the surrounding step
        has already replaced the plan wholesale (manual-mode replan,
        clear_schedule).
        """
        plan = self._fixed_plans.get(self._active_fixed_plan)
        if plan is None:
            self._fixed_plan_applied_slots = []
            self._fixed_plan_base_snapshot = None
            return
        if reset_base or self._fixed_plan_base_snapshot is None:
            self._drop_applied_fixed_slots()
        else:
            self._retract_fixed_plan()
        self._fixed_plan_base_snapshot = (
            list(self._charge_hours),
            list(self._discharge_hours),
            list(self._pv_charge_hours),
        )
        now = dt_util.now()
        tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        (
            self._charge_hours,
            self._discharge_hours,
            self._pv_charge_hours,
            self._fixed_plan_applied_slots,
        ) = apply_fixed_plan(
            self._charge_hours,
            self._discharge_hours,
            self._pv_charge_hours,
            plan,
            [schedule_today_str(now), tomorrow],
            self._source_slots(),
        )

    def _install_replan_listener(self) -> None:
        """(Re)install the time-change listener for replan hours.

        Unsubscribes any previously installed listener and, if at least one
        replan hour is configured, registers a new one that fires at the
        top of each configured hour.
        """
        if self._replan_unsub is not None:
            self._replan_unsub()
            self._replan_unsub = None
        if not self._replan_hours:
            return

        self._replan_unsub = async_track_time_change(
            self.hass, self._run_replan,
            hour=tuple(self._replan_hours), minute=0, second=0,
        )

    def _run_replan(self, _now: datetime | None = None) -> None:
        """Run the daily replan: clean expired slots + recalc/reset.

        Mirrors the original 00:05 behavior — in auto mode the schedule is
        recomputed from EPEX prices, in manual mode the user-picked hours are
        cleared so the next day starts fresh.
        """
        if self.control_mode == MODE_MANUAL and self._active_fixed_plan is not None:
            # Reset the underlying plan, retaining only its nonexpired manual PV slots.
            self._retract_fixed_plan()
        self._clean_expired_slots()
        if self.control_mode == MODE_AUTO:
            self.calculate_auto_schedule()
        elif self.control_mode == MODE_MANUAL:
            # In manual mode the user-picked per-day hours are cleared so
            # the next day starts fresh; an active fixed plan is re-applied
            # on top of the cleared base so it keeps recurring daily.
            self._charge_hours = []
            self._discharge_hours = []
            if self._active_fixed_plan is not None:
                self._apply_fixed_plan(reset_base=True)
            _LOGGER.info("Daily schedule reset (manual mode)")
        self.record_settings(origin="schedule")
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def toggle_hour(self, hour: int, date_str: str | None = None, *, context: Context | None = None) -> None:
        """Cycle an hour: idle → charge → pv_charge → discharge → blocked → idle.

        'blocked' in this cycle means blocked for both charging and discharging
        (recurring, hour-of-day only).

        Args:
            hour: Hour of day (0-23).
            date_str: ISO date string (YYYY-MM-DD). Defaults to today.
        """
        (
            self._charge_hours,
            self._discharge_hours,
            self._pv_charge_hours,
            self._blocked_charging_hours,
            self._blocked_discharging_hours,
            no_op,
        ) = schedule_toggle_hour(
            hour,
            date_str,
            self._charge_hours,
            self._discharge_hours,
            self._pv_charge_hours,
            self._blocked_charging_hours,
            self._blocked_discharging_hours,
            self._source_slots(),
        )
        if no_op:
            return
        self._record_schedule_edit(local_hour_slots(date_str or self._today_str(), hour))
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def set_hour_action(self, hour: int, action: str, date_str: str | None = None, *, context: Context | None = None) -> None:
        """Set a specific hour to charge, discharge, blocked, or idle.

        The recurring ``blocked_charging_hours`` / ``blocked_discharging_hours``
        lists are preserved across non-blocked actions so that a per-day
        override (e.g. picked from the plan card for a blocked bar) only
        applies to ``(date_str, hour)`` while the same hour on future days
        stays blocked. To remove the block entirely, use the dedicated
        ``set_blocked_charging_hours`` / ``set_blocked_discharging_hours``
        services.

        Args:
            hour: Hour of day (0-23).
            action: One of ACTION_CHARGE, ACTION_DISCHARGE, ACTION_BLOCKED, ACTION_IDLE.
            date_str: ISO date string (YYYY-MM-DD). Defaults to today.
        """
        (
            self._charge_hours,
            self._discharge_hours,
            self._pv_charge_hours,
            self._blocked_charging_hours,
            self._blocked_discharging_hours,
            no_op,
        ) = schedule_set_hour_action(
            hour,
            action,
            date_str,
            self._charge_hours,
            self._discharge_hours,
            self._pv_charge_hours,
            self._blocked_charging_hours,
            self._blocked_discharging_hours,
            self._source_slots(),
        )
        if no_op:
            return
        self._record_schedule_edit(local_hour_slots(date_str or self._today_str(), hour))
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def _record_schedule_edit(self, targets: list[ScheduleSlot]) -> None:
        """Save daily edits in the base without reapplying the fixed overlay yet."""
        if self._active_fixed_plan is None:
            return
        current = (self._charge_hours, self._discharge_hours, self._pv_charge_hours)
        base = self._fixed_plan_base_snapshot or current
        self._fixed_plan_base_snapshot = tuple(
            sort_slots(subtract_slots(previous, targets) + [
                (max(start, begin), min(end, finish))
                for start, end in edited for begin, finish in targets
                if start < finish and begin < end
            ])
            for previous, edited in zip(base, current)
        )

    def _set_price_sources(self, data: Mapping[str, Any]) -> None:
        self._tariffs = _configured_tariffs(data)
        self._import_source = EpexSource(*self._tariffs["import"])
        self._export_source = EpexSource(*self._tariffs["export"])

    def _price_intervals(self) -> tuple[list[PriceInterval], list[PriceInterval]]:
        buy = self._import_source.intervals(self.hass)
        if self._export_source == self._import_source:
            return buy, buy
        return buy, self._export_source.intervals(self.hass)

    def _covered_tariffs(
        self, buy: list[PriceInterval], sell: list[PriceInterval], now: datetime,
    ) -> dict[str, list[str]]:
        return {
            key: self._tariffs[key] for key, intervals in (("import", buy), ("export", sell))
            if any(period.end > now for period in intervals)
        }

    async def async_set_tariff(self, key: str, formula: str, context: Context | None = None) -> None:
        """Commit a validated tariff between control ticks and publish it now."""
        async with self._control_lock:
            data = dict(self.config_entry.data)
            if formula == data.get(key, ""):
                return
            if formula:
                data[key] = formula
            else:
                data.pop(key, None)
            # Changing tariffs invalidates a reviewed wizard summary, even while Off.
            data.pop("pending_gx", None)
            if self.control_mode == MODE_AUTO or data.get("previous_mode") == MODE_AUTO:
                data[CONF_REPLAN_TARIFFS] = True
            self.hass.config_entries.async_update_entry(self.config_entry, data=data)
            self._set_price_sources(data)
            self.record_settings(context)
        await self.async_refresh()

    def _source_slots(self) -> list[ScheduleSlot]:
        buy, sell = self._price_intervals()
        return sort_slots([item.slot for item in buy + sell])

    def set_slot_action(self, start_time: str, action: str, *, context: Context | None = None) -> None:
        """Edit one published priced interval by instant, with no invalid side effects."""
        from homeassistant.exceptions import ServiceValidationError

        start = parse_epex_start_time(start_time)
        if start is None or action not in (ACTION_CHARGE, ACTION_PV_CHARGE, ACTION_DISCHARGE, ACTION_IDLE):
            raise ServiceValidationError("Expected an offset-bearing start_time and a supported action")
        now = dt_util.as_utc(dt_util.now())
        published = (self.data.prices_today + self.data.prices_tomorrow) if self.data else []
        target = next((item for item in published if item.get("price") is not None
                       and parse_epex_start_time(item.get("start_time")) == start), None)
        end = parse_epex_start_time(target.get("end_time")) if target else None
        if end is None or end <= now:
            raise ServiceValidationError("Target must be a current or future published priced interval")
        # Revalidate against the source in case publication is stale or unavailable.
        if not any(begin <= start < end <= finish for begin, finish in self._source_slots()):
            raise ServiceValidationError("Target price interval is no longer available")
        slot = (start, end)
        self._charge_hours = subtract_slots(self._charge_hours, [slot])
        self._discharge_hours = subtract_slots(self._discharge_hours, [slot])
        self._pv_charge_hours = subtract_slots(self._pv_charge_hours, [slot])
        if action == ACTION_CHARGE:
            self._charge_hours = sort_slots(self._charge_hours + [slot])
        elif action == ACTION_DISCHARGE:
            self._discharge_hours = sort_slots(self._discharge_hours + [slot])
        elif action == ACTION_PV_CHARGE:
            self._pv_charge_hours = sort_slots(self._pv_charge_hours + [slot])
        self._record_schedule_edit([slot])
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    def clear_schedule(self, *, context: Context | None = None) -> None:
        """Clear all scheduled hours."""
        (
            self._charge_hours,
            self._discharge_hours,
            self._pv_charge_hours,
            self._blocked_charging_hours,
            self._blocked_discharging_hours,
        ) = schedule_clear_all()
        if self._active_fixed_plan is not None:
            # An active fixed plan keeps enforcing its hours, so re-apply
            # it on the cleared base instead of leaving it dangling.
            self._apply_fixed_plan(reset_base=True)
        self._last_schedule_update = dt_util.now()
        self._schedule_edited(context)

    # ------------------------------------------------------------------
    # Plan persistence
    # ------------------------------------------------------------------
    #
    # The charge/discharge/pv_charge plan and the blocked-hour lists are
    # written to a Home Assistant ``Store`` on every change and reloaded
    # on startup. The Store payload is intentionally minimal: slot lists
    # are serialized as ``[[start_time, end_time], ...]`` and the schedule update
    # timestamp as an ISO string (or ``None``). Malformed entries are
    # silently dropped at load time so a corrupted Store can never wedge
    # the integration; the user can always press the **Recalculate
    # Schedule** button to rebuild the plan.
    #
    # On startup, if the Store is empty the coordinator's in-memory state
    # is left untouched. This is important for two reasons:
    #   1. A fresh install must not auto-replan (the user has explicitly
    #      asked for that behavior).
    #   2. Migrating from a version that did not write to the Store
    #      leaves the RestoreEntity-restored state on the coordinator
    #      intact, so blocked hours / replan hours / control mode are
    #      still recovered.
    #
    # Once the user changes anything, the next save populates the Store
    # and the migration path is no longer needed.

    @staticmethod
    def _serialize_slots(slots: list[ScheduleSlot]) -> list[list[Any]]:
        """Serialize schedule slots for JSON storage."""
        return serialize_slots(slots)

    @staticmethod
    def _deserialize_slots(raw: Any) -> list[ScheduleSlot]:
        """Deserialize slot list from JSON, dropping any malformed entry."""
        return deserialize_slots(raw)

    @staticmethod
    def _deserialize_hours(raw: Any) -> list[int]:
        """Deserialize an hour-of-day list, dropping any out-of-range value."""
        return deserialize_hours(raw)

    @property
    def schedule_ready(self) -> bool:
        return self._plan_store_ready and not self._store_load_failed

    @property
    def legacy_release_entity(self) -> str | None:
        return self._discharge_release_entity

    async def async_resolve_legacy(self, entity_id: str, *, target: dict | None = None) -> bool:
        """Commit explicit resolution or a verified, actuator-specific obligation."""
        if not entity_id or not self.schedule_ready or self._shutdown_requested:
            return False
        return await self._async_save_schedule(verify=True, resolve_entity=entity_id, target=target)

    async def _async_save_schedule(
        self, *, verify: bool = False, tariff_request: _TariffSaveRequest | None = None,
        resolve_entity: str | None = None, target: dict | None = None, transferred: bool = False,
    ) -> bool:
        """Persist plan and release obligation together, in write order."""
        async with self._store_lock:
            if self._store_load_failed:
                return False
            if tariff_request is not None and self._tariff_save_request is not tariff_request:
                return False
            # Build inside the lock so a queued schedule save cannot erase cleanup.
            payload = build_plan_payload(
                charge_hours=self._charge_hours,
                discharge_hours=self._discharge_hours,
                pv_charge_hours=self._pv_charge_hours,
                blocked_charging_hours=self._blocked_charging_hours,
                blocked_discharging_hours=self._blocked_discharging_hours,
                fixed_plans=self._fixed_plans,
                active_fixed_plan=self._active_fixed_plan,
                last_schedule_update=self._last_schedule_update,
            )
            if self._fixed_plan_base_snapshot is not None:
                payload["fixed_plan_base"] = [serialize_slots(slots) for slots in self._fixed_plan_base_snapshot]
                payload["fixed_plan_applied"] = serialize_slots(self._fixed_plan_applied_slots)
            if resolve_entity and self._discharge_release_entity != resolve_entity:
                return False
            payload["discharge_release_entity"] = None if resolve_entity else self._discharge_release_entity
            hold = target if resolve_entity else self.migration_hold
            if hold is not None and not transferred:
                payload["migration_hold"] = hold
            recovery = self._soc_recovery_checkpoint
            recovery.write_to(payload)
            verify = verify or self._soc_recovery_dirty
            if self._planned_tariffs is not None:
                payload["auto_plan_tariffs"] = self._planned_tariffs
            try:
                await self._store.async_save(payload)
                # During stopping, Store buffers the payload for final_write and
                # async_load would only read that buffer back.
                if verify and self.hass.state is CoreState.stopping:
                    return False
                # HA Store logs some disk failures without raising them.
                if verify and await self._store.async_load() != payload:
                    _LOGGER.warning("Charge control state was not persisted — retrying")
                    return False
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Failed to persist charge plan to Store", exc_info=True)
                return False
            if resolve_entity or transferred:
                self._discharge_release_entity = payload["discharge_release_entity"]
                self.migration_hold = payload.get("migration_hold")
            if self._soc_recovery_checkpoint == recovery:
                self._soc_recovery_dirty = False
            return True

    def _async_schedule_save(self) -> None:
        """Schedule a fire-and-forget save of the current plan.

        Used by the public mutators (``set_charge_hours``,
        ``toggle_hour``, ...) so the call site stays sync and the
        disk write does not block the caller.

        No-op during setup or shutdown. This prevents the text
        entities' ``async_added_to_hass`` from clobbering the
        persisted plan during HA startup — see the comment on the
        ``_suspend_save`` attribute in ``__init__``.
        """
        if self._controls_ready and (not self._plan_store_ready or self._soc_observations.awaiting_restart):
            self._observe_soc(*self._soc_readings())
        if self._suspend_save:
            return
        self._queue_schedule_save()

    def _queue_schedule_save(self) -> None:
        """Track an accepted save so shutdown drains it before replacement."""
        task = self.hass.async_create_task(self._async_save_schedule())
        self._schedule_save_tasks.add(task)
        task.add_done_callback(self._schedule_save_tasks.discard)

    def _prepare_tariff_replan(self) -> None:
        """Apply available intervals under the control lock and queue their checkpoint."""
        entry_data = self.config_entry.data
        if (
            not entry_data.get(CONF_REPLAN_TARIFFS) or not self._plan_store_ready
            or self._shutdown_requested or self.hass.state in (CoreState.stopping, CoreState.final_write)
            or self._tariffs != _configured_tariffs(entry_data)
        ):
            return
        if self.control_mode != MODE_AUTO:
            if self.control_mode == MODE_OFF and entry_data.get("previous_mode") == MODE_AUTO:
                return
            if self._tariff_save_request is None or self._tariff_save_request[0] is not entry_data:
                self._tariff_save_request = (entry_data, None)
            return
        buy, sell = self._price_intervals()
        now = dt_util.now()
        covered = self._covered_tariffs(buy, sell, now)
        # The stored directions show which half of a partial plan already survived a save.
        partial = covered != self._tariffs
        queued = self._tariff_save_request
        if queued is not None and queued[0] is entry_data and queued[1] == covered:
            return
        if not covered or (partial and covered == self._planned_tariffs and not self._tariff_save_failed):
            return
        if self._apply_auto_schedule(buy, sell, now):
            self._planned_tariffs = covered
            self.record_settings(origin="integration")
            self._tariff_save_request = (entry_data, covered)

    async def _async_persist_tariffs(self) -> None:
        """Drain the latest tariff checkpoint without delaying the RAM watchdog."""
        while (request := self._tariff_save_request) is not None:
            entry_data, covered = request
            saved = covered is None or await self._async_save_schedule(verify=True, tariff_request=request)
            if self._tariff_save_request is not request:
                continue
            self._tariff_save_request = None
            self._tariff_save_failed = not saved
            running = not self._shutdown_requested and self.hass.state not in (
                CoreState.stopping, CoreState.final_write,
            )
            if (
                saved and running and self.config_entry.data is entry_data
                and (self.control_mode != MODE_AUTO or covered == self._planned_tariffs == self._tariffs)
            ):
                data = dict(entry_data)
                data.pop(CONF_REPLAN_TARIFFS, None)
                self.hass.config_entries.async_update_entry(self.config_entry, data=data)

    def _tariff_save_in_progress(self) -> bool:
        return self._tariff_save_task is not None and not self._tariff_save_task.done()

    async def _async_load_schedule(self) -> bool:
        """Restore the plan and finish any tariff change that required a reload."""
        await self._async_restore_schedule()
        if (
            self.schedule_ready and not self.legacy_release_entity
            and not self.config_entry.data.get("migration_pending")
        ):
            if self.migration_hold is not None and not (
                await self._gx.adopt_hold(self.migration_hold)
                and await self._async_save_schedule(verify=True, transferred=True)
            ):
                self._store_load_failed = True
            else:
                self._control.finish_restore(
                    price_unavailable=self.grid_feed_in_control_enabled and self._get_current_price_ct() is None,
                )
        replan = bool(self.config_entry.data.get(CONF_REPLAN_TARIFFS))
        self._prepare_tariff_replan()
        self._controls_ready = True
        return replan

    async def _async_restore_schedule(self) -> None:
        """Load the plan from the Store and apply it to the coordinator.

        If the Store is empty (fresh install, first ever start, or a
        migration from a pre-persistence version), the coordinator's
        in-memory state is left untouched. This is the desired behavior
        because:

        * A fresh install must not auto-replan (the user explicitly
          requested no replan on HA restart).
        * On a migration, the RestoreEntity callbacks on
          ``text.py``/``select.py`` have already restored blocked hours,
          replan hours and the control mode into the coordinator; the
          Store load must not wipe them.
        """
        self._observe_soc(*self._soc_readings())
        self._store_load_attempt = self.hass.loop.time()
        try:
            data = await self._store.async_load()
        except Exception:  # noqa: BLE001
            if not self._plan_store_ready and not self._store_load_failed:
                # Even explicit Force Charge must respect a potentially saved Max SOC stop.
                self._charge_blocked_by_soc = True
            self._store_load_failed = True
            _LOGGER.warning("Failed to load charge plan from Store", exc_info=True)
            return

        stored = _RecoveryCheckpoint.from_plan(data)
        before_plan = self._observe_soc(*self._soc_readings()).candidate(stored.active)
        self._apply_stored_plan(data)
        self.record_settings(origin="restoration")
        self._store_load_failed = False
        if not self._plan_store_ready:
            self._plan_store_ready = True
            self._restore_recovery(stored, before_plan)

    def _apply_stored_plan(self, data: Any) -> None:
        """Install the stored slots before reconciling charging eligibility."""
        release_entity = data.get("discharge_release_entity") if isinstance(data, dict) else None
        if isinstance(data, dict):
            self.migration_hold = data.get("migration_hold")
        if isinstance(release_entity, str) and release_entity:
            self._discharge_release_entity = release_entity

        applied = apply_loaded_plan(data)
        if applied is None:
            # Empty Store or unsupported payload shape: keep whatever the
            # RestoreEntity callbacks already populated.
            return

        self._planned_tariffs = data.get("auto_plan_tariffs")
        entry_data = self.config_entry.data
        if (
            self.control_mode == MODE_AUTO and self._planned_tariffs is not None
            and self._tariffs == _configured_tariffs(entry_data)
        ):
            # Config entries and plans are saved separately. Either write may survive a crash.
            needs_replan = self._planned_tariffs != self._tariffs
            if needs_replan != bool(entry_data.get(CONF_REPLAN_TARIFFS)):
                updated = dict(entry_data)
                if needs_replan:
                    updated[CONF_REPLAN_TARIFFS] = True
                else:
                    del updated[CONF_REPLAN_TARIFFS]
                self.hass.config_entries.async_update_entry(self.config_entry, data=updated)
        self._charge_hours = applied["charge_hours"]
        self._discharge_hours = applied["discharge_hours"]
        self._pv_charge_hours = applied["pv_charge_hours"]
        self._blocked_charging_hours = applied["blocked_charging_hours"]
        self._blocked_discharging_hours = applied["blocked_discharging_hours"]
        self._fixed_plans = applied["fixed_plans"]
        self._active_fixed_plan = applied["active_fixed_plan"]
        base = data.get("fixed_plan_base")
        if isinstance(base, list) and len(base) == 3:
            self._fixed_plan_base_snapshot = tuple(deserialize_slots(slots) for slots in base)
            self._fixed_plan_applied_slots = deserialize_slots(data.get("fixed_plan_applied"))
        self._last_schedule_update = applied["last_schedule_update"]
        self._schedule_loaded_from_store = applied["loaded"]
        _LOGGER.info(
            "Loaded charge plan from Store: %d charge, %d discharge, %d pv_charge slots",
            len(self._charge_hours),
            len(self._discharge_hours),
            len(self._pv_charge_hours),
        )

    # ------------------------------------------------------------------
    # EPEX data extraction helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _find_epex_data(attributes: dict[str, Any]) -> list[dict[str, Any]]:
        """Find the list of price entries from EPEX entity attributes."""
        return find_epex_data(attributes)

    @staticmethod
    def _extract_price_ct(item: dict[str, Any]) -> float | None:
        """Extract price in ct/kWh from a single EPEX entry."""
        return extract_price_ct(item)

    # ------------------------------------------------------------------
    # Auto schedule calculation from EPEX prices
    # ------------------------------------------------------------------

    def calculate_auto_schedule(self) -> bool:
        """Calculate optimal charge/discharge hours from EPEX spot prices."""
        buy, sell = self._price_intervals()
        now = dt_util.now()
        applied = self._apply_auto_schedule(buy, sell, now)
        if applied:
            self._planned_tariffs = (
                self._covered_tariffs(buy, sell, now)
                if self.config_entry.data.get(CONF_REPLAN_TARIFFS) else self._tariffs
            )
            self._async_schedule_save()
        return applied

    def _apply_auto_schedule(
        self, import_prices: list[PriceInterval], export_prices: list[PriceInterval], now: datetime,
    ) -> bool:
        """Apply a plan only when the planner has usable current or future intervals."""
        pv_charge = (
            self._fixed_plan_base_snapshot[2]
            if self._fixed_plan_base_snapshot is not None else self._pv_charge_hours
        )
        result = planning_calculate_auto_schedule(
            import_prices=import_prices,
            export_prices=export_prices,
            control_mode=self.control_mode,
            cheapest_hours=self.cheapest_hours,
            expensive_hours=self.expensive_hours,
            charge_price_threshold=self.charge_price_threshold,
            discharge_price_threshold=self.discharge_price_threshold,
            relative_auto_mode=self.relative_auto_mode,
            observe=self.decision_recorder.planning if self.decision_recorder else None,
            blocked_charging_hours=self._blocked_charging_hours,
            blocked_discharging_hours=self._blocked_discharging_hours,
            pv_charge_hours=pv_charge,
            now=now,
        )
        if result is None:
            return False
        charge_slots, discharge_slots = result
        self._charge_hours = charge_slots
        self._discharge_hours = discharge_slots
        if self._active_fixed_plan is not None:
            self._pv_charge_hours = list(pv_charge)
            # Fresh auto slots are the new base, even where the previous overlay acted.
            self._fixed_plan_applied_slots = []
            # Merge the active fixed plan on top of the fresh auto plan.
            self._apply_fixed_plan(reset_base=True)
        self._last_schedule_update = now
        return True

    # ------------------------------------------------------------------
    # Decision engine
    # ------------------------------------------------------------------

    def _get_battery_soc(self) -> float | None:
        """Get current battery SOC, or None if unavailable."""
        return self.gx_reading("soc").value

    @staticmethod
    def _normalize_price_eur_per_kwh(
        state_value: str | float | int | None,
        attributes: dict[str, Any],
    ) -> float | None:
        """Normalize an EPEX state value to EUR/kWh for cost accounting."""
        return normalize_price_eur_per_kwh(state_value, attributes)

    def _get_current_price_ct(self) -> float | None:
        """Read the EPEX spot price in the same unit as ``grid_feed_in_price_threshold``.

        Returns ``None`` when the EPEX sensor is unavailable or unparseable.
        Used to determine the reduced-mode status before computing the
        setpoint, so the PV-Charge/Discharge setpoints can be clamped to
        the active feed-in limit in the same tick.
        """
        return self._export_source.current_ct(self.hass)

    def _read_meter_delta(
        self,
        *,
        entity_id: str | None,
        last_attr: str,
    ) -> tuple[bool, float | None]:
        """Return a positive meter delta and update the stored baseline."""
        last_kwh = getattr(self, last_attr)
        role = "import" if last_attr == "_last_grid_consumption_kwh" else "export"
        value = get_entity_float(self.hass, entity_id, unit="kWh") if entity_id else self.gx_reading(role).value
        new_last, delta = read_meter_delta(value, last_kwh)
        if new_last is not None:
            setattr(self, last_attr, new_last)
            return True, delta
        return False, None

    def _update_cost_tracking(self, import_eur: float | None, export_eur: float | None) -> None:
        """Update cumulative grid energy costs, revenue, and kWh import/export."""
        updated_consumption, consumption_delta_kwh = self._read_meter_delta(
            entity_id=self._grid_consumption_entity,
            last_attr="_last_grid_consumption_kwh",
        )
        updated_feed_in, feed_in_delta_kwh = self._read_meter_delta(
            entity_id=self._grid_feed_in_energy_entity,
            last_attr="_last_grid_feed_in_kwh",
        )

        new_cost, new_revenue, new_import, new_export, baselines_changed = (
            accumulate_cost_tracking(
                consumption_delta_kwh=consumption_delta_kwh,
                feed_in_delta_kwh=feed_in_delta_kwh,
                buy_price=import_eur,
                sell_price=export_eur,
                cost=self._grid_energy_cost,
                revenue=self._grid_energy_revenue,
                import_kwh=self._grid_energy_import,
                export_kwh=self._grid_energy_export,
            )
        )
        self._grid_energy_cost = new_cost
        self._grid_energy_revenue = new_revenue
        self._grid_energy_import = new_import
        self._grid_energy_export = new_export

        if updated_consumption or updated_feed_in or baselines_changed:
            self._last_cost_update = dt_util.now()

    def _sample_solar_surplus(self) -> None:
        """Append a solar surplus sample and recompute the 15-min sliding mean.

        Skips silently when the optional entity is not configured, unavailable,
        or has an invalid/non-numeric state. Negative values are treated as zero.
        The deque is trimmed to the last 15 minutes on every call.
        """
        self._solar_surplus_mean = sample_solar_surplus(
            self.hass, self._solar_surplus_entity, self._solar_samples
        )

    def _soc_latches(self) -> SocHysteresisState:
        return SocHysteresisState(
            self._charge_blocked_by_soc, self._discharge_blocked_by_soc, self._discharge_solar_only,
        )

    def _update_soc_hysteresis(self, soc: float) -> None:
        """Update SOC hysteresis blocked flags (Schmitt-trigger style)."""
        new_state = decision_update_soc_hysteresis(
            soc,
            max_soc=self.max_soc,
            min_soc=self.min_soc,
            hysteresis=self.soc_hysteresis,
            has_solar_surplus=self._solar_surplus_entity is not None,
            state=self._soc_latches(),
        )
        self._charge_blocked_by_soc = new_state.charge_blocked_by_soc
        self._discharge_blocked_by_soc = new_state.discharge_blocked_by_soc
        self._discharge_solar_only = new_state.discharge_solar_only

    async def async_refresh_operator_control(self, *, cancel_recovery: bool) -> None:
        """Apply an operator edit, remembering cancellation even between two ticks."""
        # A recently removed GX reference can still have an unread recovery on disk.
        if cancel_recovery and (
            self._soc_recovery_checkpoint.active or self._soc_observations.active or not self._plan_store_ready
        ):
            self._soc_observations.active = False
            if self._plan_store_ready:
                self._update_recovery_checkpoint()
            self._soc_recovery_dirty = True
        self._observe_soc(*self._soc_readings())
        self.gx_tick()
        try:
            await self._control.flush()
            await self.async_request_refresh()
        finally:
            if cancel_recovery and self._soc_recovery_dirty and (
                not self._plan_store_ready or not await self._async_save_schedule(verify=True)
            ):
                raise HomeAssistantError("Could not persist SOC recovery cancellation")

    def _restore_recovery(self, stored: _RecoveryCheckpoint, before_plan: _ChargeCandidate | None) -> None:
        """Merge the checkpoint with subsequent observations, including on shutdown."""
        observed = self._soc_observations
        observed.cutoff_known |= stored.max_soc_stop is not None
        if observed.charge_blocked is None:
            observed.charge_blocked = stored.max_soc_stop == "paused_by_max_soc"
        soc, gx_minimum = self._soc_readings()
        self._observe_soc(soc, gx_minimum)
        active = stored.active if observed.active is None else observed.active
        self._charge_blocked_by_soc = observed.charge_blocked
        if observed.awaiting_restart is None:
            observed.awaiting_restart = stored.max_soc_stop is not None
        candidate = observed.candidate(stored.active)
        restored_request = candidate is not None and candidate != before_plan
        if restored_request:
            observed.charge_request_changed(dt_util.now(), self.action_confirm_seconds)
        self._apply_charge_confirmation(observed, candidate)
        if observed.awaiting_restart and not self._charge_blocked_by_soc and observed.released_at is None:
            observed.released_at = candidate.since if candidate is not None else dt_util.now()
        # The stored initial intent is now known. Both histories continue from this candidate.
        observed.active = active
        observed.with_recovery = observed.without_recovery = candidate
        self._soc_recovery_checkpoint = stored
        self._update_recovery_checkpoint()
        if observed.awaiting_restart and restored_request:
            # The restored plan supplied this request. A later real control edit can still confirm it.
            self._last_action_demand = self._action_demand(*self._recovery_status(soc, gx_minimum))

    def _soc_readings(self) -> tuple[float | None, float | None]:
        minimum = self.gx_reading("minimum_soc").value if self._recovery_enabled else None
        return self._get_battery_soc(), minimum

    def _recovery_target(self, gx_minimum: float) -> float:
        """The configured minimum and buffer cannot override Max SOC."""

        buffered = float(Decimal(str(gx_minimum)) + self._soc_recovery_target_offset)
        return min(buffered, self.max_soc)

    @property
    def _awaiting_migration_choice(self) -> bool:
        return self.control_mode == MODE_OFF and (
            self.migration_pending or requires_manual_activation(self.config_entry)
        )

    def _recovery_intent(self, soc: float | None, gx_minimum: float | None) -> bool | None:
        """Return any decisive change to recovery intent for this pair of readings."""
        if self._awaiting_migration_choice:
            return None
        if not self.charge_allowed or not self._recovery_enabled:
            return False
        if soc is None or gx_minimum is None:
            return None
        if soc >= self._recovery_target(gx_minimum):
            return False
        if self.control_mode in (MODE_AUTO, MODE_MANUAL) and (
            Decimal(str(gx_minimum)) - Decimal(str(soc)) >= self._soc_recovery_offset
        ):
            return True
        return None

    def _observe_soc(
        self, soc: float | None, gx_minimum: float | None, *, observed_at: datetime | None = None,
    ) -> _SocObservations:
        observed = self._soc_observations
        intent = self._recovery_intent(soc, gx_minimum)
        now = (observed_at or dt_util.now()).astimezone(UTC)
        ordinary = self._action_demand(None, None, now=now)
        active = observed.active if intent is None else intent
        recovering = ordinary
        if active is not False:
            recovering = self._action_demand(*self._recovery_inputs(soc, gx_minimum, True), now=now)
        observed.observe(
            intent=intent, charge_block=charge_block_transition(soc, self.max_soc, self.soc_hysteresis),
            ordinary=ordinary.charging_action if soc is not None else None,
            recovering=recovering.charging_action if soc is not None else None,
            now=now,
        )
        # A request can end and return before the next control tick publishes an action.
        candidate = observed.without_recovery
        if self._last_published_action in _CHARGING_ACTIONS and (
            candidate is None or candidate.action != self._last_published_action
        ):
            observed.charge_request_changed(now, self.action_confirm_seconds)
        if observed.charge_blocked is not False:
            observed.controls_before_release = ordinary
        return observed

    def _apply_charge_confirmation(
        self, observed: _SocObservations, candidate: _ChargeCandidate | None,
    ) -> None:
        """Replace an interrupted charge or pending timer with its latest eligible interval."""
        if not observed.awaiting_restart:
            return
        if (
            candidate is not None or self._last_published_action in _CHARGING_ACTIONS
            or self._pending_action in _CHARGING_ACTIONS
        ):
            self._resolve_published_action(ACTION_IDLE, immediate=True)
        if candidate is not None:
            if observed.controls_before_release is not None:
                # An edit made while SOC was blocked already existed when the release arrived.
                self._last_action_demand = observed.controls_before_release
                observed.controls_before_release = None
            self._pending_action = candidate.action
            self._pending_action_since = candidate.since

    def _recovery_status(self, soc: float | None, gx_minimum: float | None) -> tuple[float | None, str | None]:
        """Resolve the live target or an interruption to an unfinished recovery."""
        if not self._plan_store_ready:
            return None, None
        intent = self._recovery_intent(soc, gx_minimum)
        active = self._soc_observations.active if intent is None else intent
        return self._recovery_inputs(soc, gx_minimum, bool(active))

    def _recovery_inputs(
        self, soc: float | None, gx_minimum: float | None, active: bool,
    ) -> tuple[float | None, str | None]:
        if not active:
            return None, None
        if gx_minimum is None:
            return None, "gx_minimum_unavailable"
        target = self._recovery_target(gx_minimum)
        if soc is None:
            return target, "battery_soc_unavailable"
        return target, None

    @property
    def _awaiting_recovery_restore(self) -> bool:
        """Scheduled control must wait to learn whether recovery preempts its slots."""
        return bool(
            self._recovery_enabled and not self._plan_store_ready
            and self.control_mode in (MODE_AUTO, MODE_MANUAL)
        )

    def _action_demand(
        self, recovery_target: float | None, pause_reason: str | None, *, now: datetime | None = None,
    ) -> ActionDemand:
        """Resolve recovery and schedule demand before applying SOC protection."""
        now = now or dt_util.now()
        scheduled = self.control_mode in (MODE_AUTO, MODE_MANUAL)
        has_solar = self._solar_surplus_entity is not None
        return ActionDemand(
            mode=self.control_mode,
            recovery_allowed=scheduled and self.charge_allowed,
            recovery_target=recovery_target if scheduled else None,
            recovery_paused=scheduled and pause_reason is not None,
            # PV slots use the existing surplus independently of grid-charge permission.
            pv_charge=scheduled and has_solar and active_slot(self._pv_charge_hours, now),
            charge=self.control_mode == MODE_FORCE_CHARGE or (
                scheduled and self.charge_allowed and active_slot(self._charge_hours, now)
            ),
            discharge=self.control_mode == MODE_FORCE_DISCHARGE or (
                scheduled and self.discharge_allowed and active_slot(self._discharge_hours, now)
            ),
            max_soc=self.max_soc, min_soc=self.min_soc, hysteresis=self.soc_hysteresis,
            has_solar_surplus=has_solar,
        )

    def _update_recovery_checkpoint(self) -> bool:
        """Record observed intent and protection, including a final observation on shutdown."""
        # Preserve the operator's recovery intent while Off, but persist live
        # Max SOC crossings even before they choose a mode.
        observed = self._soc_observations
        active = self._soc_recovery_checkpoint.active if self._awaiting_migration_choice else bool(observed.active)
        checkpoint = self._soc_recovery_checkpoint.update(
            active, bool(observed.charge_blocked), bool(observed.awaiting_restart),
        )
        changed = checkpoint != self._soc_recovery_checkpoint
        self._soc_recovery_checkpoint = checkpoint
        self._soc_recovery_dirty |= changed
        return changed

    def _determine_action(self, *, publish: bool = False) -> str:
        """Evaluate settings and safety together using one SOC sample."""
        soc, gx_minimum = self._soc_readings()
        observed = self._observe_soc(soc, gx_minimum)
        self._soc_recovery_target, self._soc_recovery_pause_reason = self._recovery_status(soc, gx_minimum)
        demand = self._action_demand(self._soc_recovery_target, self._soc_recovery_pause_reason)
        previous = self._soc_latches()
        starting_latches = previous
        if observed.charge_blocked is not None:
            starting_latches = replace(previous, charge_blocked_by_soc=observed.charge_blocked)
        if publish:
            self._apply_charge_confirmation(observed, observed.without_recovery)
        action, latches = demand.evaluate(soc, starting_latches)
        self._charge_blocked_by_soc = latches.charge_blocked_by_soc
        self._discharge_blocked_by_soc = latches.discharge_blocked_by_soc
        self._discharge_solar_only = latches.discharge_solar_only
        if publish:
            if self.decision_recorder:
                self.decision_recorder.demand(soc, gx_minimum, demand, previous, action, latches)
            action = self._publish_demand(demand, soc, previous, action)

        if self._awaiting_recovery_restore:
            return ACTION_IDLE
        if publish and action in _CHARGING_ACTIONS:
            observed.awaiting_restart = False
        if not self._plan_store_ready:
            return action
        changed = self._update_recovery_checkpoint()
        # The first decision may start or complete recovery while RestoreEntity
        # saves are still suppressed. Queue each transition behind older writes.
        if self._soc_recovery_dirty and (changed or not self._schedule_save_tasks):
            self._queue_schedule_save()
        return action

    def _publish_demand(
        self, demand: ActionDemand, soc: float | None, previous: SocHysteresisState, action: str,
    ) -> str:
        """Apply restart confirmation to sensor changes and immediate operator edits."""
        if self._awaiting_recovery_restore:
            self._last_action_demand = None
            return self._resolve_published_action(ACTION_IDLE, immediate=True)
        # Compare controls against the same sample and latches. An unrelated edit
        # coinciding with SOC recovery must preserve its confirmation timer.
        last = self._last_action_demand
        observed = self._soc_observations
        recovering_from_max = (
            previous.charge_blocked_by_soc or observed.awaiting_restart
            or observed.recently_released(dt_util.now(), self.action_confirm_seconds)
        )
        if last is None and recovering_from_max and action in (ACTION_IDLE, *_CHARGING_ACTIONS):
            # A restored Max SOC pause is a confirmed idle decision, even if the
            # first live sample already clears the hysteresis threshold.
            self._last_published_action = ACTION_IDLE
            last = demand
        immediate = last is None
        if last is not None and demand != last:
            # A change in the GX target, including completion, is a sensor transition.
            if (
                recovering_from_max and action in _CHARGING_ACTIONS
                and last.recovery_allowed and demand.recovery_allowed
            ):
                last = replace(last, recovery_target=demand.recovery_target, recovery_paused=demand.recovery_paused)
            if (last.max_soc, last.hysteresis) == (demand.max_soc, demand.hysteresis):
                # A release and a return inside the band can both precede this control tick.
                previous = replace(previous, charge_blocked_by_soc=self._charge_blocked_by_soc)
            old_action, old_latches = last.evaluate(soc, previous)
            force_selected = demand.mode != last.mode and demand.mode in (
                MODE_FORCE_CHARGE, MODE_FORCE_DISCHARGE,
            )
            charge_selected = demand.charge and not last.charge and action == ACTION_CHARGE
            immediate = action != old_action or charge_selected or (force_selected and action != ACTION_IDLE)
            if (
                action == ACTION_DISCHARGE
                and self._discharge_solar_only != old_latches.discharge_solar_only
            ):
                self._setpoint_write_pending = True
        if last is not None or soc is not None:
            self._last_action_demand = demand
        if demand.recovery_target is not None and self._last_published_action in (
            ACTION_DISCHARGE, ACTION_PV_CHARGE,
        ):
            # Stop the previous slot's export while a recovery charge awaits confirmation.
            self._last_published_action = ACTION_IDLE
        return self._resolve_published_action(action, immediate=immediate)

    def _resolve_published_action(self, live_action: str, *, immediate: bool = False) -> str:
        """Apply the action-change debounce to a live decision-engine result."""
        result = decision_resolve_published_action(
            live_action,
            immediate=immediate,
            control_mode=self.control_mode,
            action_confirm_seconds=self.action_confirm_seconds,
            discharge_blocked_by_soc=self._discharge_blocked_by_soc,
            charge_blocked_by_soc=self._charge_blocked_by_soc,
            state=DebounceState(
                last_published_action=self._last_published_action,
                pending_action=self._pending_action,
                pending_action_since=self._pending_action_since,
            ),
            now=dt_util.now(),
        )
        self._last_published_action = result.state.last_published_action
        self._pending_action = result.state.pending_action
        self._pending_action_since = result.state.pending_action_since
        return result.published_action

    def _setpoint_settings(self) -> SetpointSettings:
        return SetpointSettings(
            charge_power=self.charge_power, discharge_power=self.discharge_power,
            idle_setpoint=self.idle_setpoint, min_grid_setpoint=self.min_grid_setpoint,
            max_grid_setpoint=self.max_grid_setpoint, pv_charge_share=self.pv_charge_share,
            reduced_max_grid_feed_in=self.reduced_max_grid_feed_in,
            feed_in_enabled=self.grid_feed_in_control_enabled,
            price_threshold=self.grid_feed_in_price_threshold, export_source=self._export_source,
        )

    def _compute_setpoint(
        self, action: str, *, is_reduced: bool = False,
        calculation: dict[str, float] | None = None, settings: SetpointSettings | None = None,
        suppress_grid_consumer: bool = False,
    ) -> float:
        """Compute the clamped grid setpoint for the given action."""
        settings = settings or self._setpoint_settings()
        site_load = meter_fallback = None
        if self.grid_import_limit_enabled and action == ACTION_CHARGE:
            if self._grid_charge_paused:
                meter_fallback = settings.idle_setpoint
            elif not self._current_grid_pair:
                if self._site_load is None or self._site_load.battery is not None:
                    held = self._held_charge_request
                    meter_fallback = held.adjusted(settings.charge_power) if held else settings.charge_power
                    if self._site_load is not None:
                        meter_fallback = self._site_load.charge_target(
                            meter_fallback, settings.charge_power, self._paired_load,
                        )
                else:
                    site_load = self._site_load.watts.low
        return decision_compute_setpoint(
            action,
            is_reduced=is_reduced,
            charge_power=settings.charge_power,
            discharge_power=settings.discharge_power,
            idle_setpoint=settings.idle_setpoint,
            min_grid_setpoint=settings.min_grid_setpoint,
            max_grid_setpoint=settings.max_grid_setpoint,
            charge_blocked_by_soc=self._charge_blocked_by_soc,
            discharge_solar_only=self._discharge_solar_only,
            solar_surplus_mean=self._solar_surplus_mean,
            pv_charge_share=settings.pv_charge_share,
            reduced_max_grid_feed_in=settings.reduced_max_grid_feed_in,
            grid_consumer_offset=(
                self._grid_consumer_offset if self.control_mode != MODE_OFF and not suppress_grid_consumer else 0.0
            ),
            battery_feedback=self._battery_feedback,
            site_load_w=site_load,
            meter_fallback=meter_fallback,
            limits=self.decision_recorder.limits if self.decision_recorder and calculation is not None else None,
            calculation=calculation,
        )

    # ------------------------------------------------------------------
    # Setpoint application
    # ------------------------------------------------------------------

    async def async_set_mode(
        self, mode: str, *, context: Context | None = None, resume: bool = False,
    ) -> None:
        """Handle both the HA mode selector and the administrator action."""
        if self.migration_pending:
            if mode != MODE_OFF:
                raise ServiceValidationError("Complete the GX migration in Repairs before selecting a mode")
            return
        if mode != MODE_OFF and requires_manual_activation(self.config_entry):
            if not resume and not await is_direct_operator(self.hass, context):
                raise ServiceValidationError("Select the first mode directly after GX setup")
            status = self._gx.status
            if not status or not status.guards.clear or status.blockers:
                raise ServiceValidationError("GX is not ready to resume")
        if not self._controls_ready or self._shutdown_requested and mode != MODE_OFF:
            raise ServiceValidationError("Controller not ready")
        if mode != MODE_OFF and self._store_load_failed:
            raise ServiceValidationError("Charge plan unavailable")
        if mode != MODE_OFF and (
            self._control.latched or self._control.cleanup
            or self._discharge_release_entity
        ):
            raise ServiceValidationError(self._control.reason or "Unresolved controller state")
        if resume and (
            self.control_mode != MODE_OFF or self._control.blocker
            or self.config_entry.data.get("previous_mode") != mode
        ):
            raise ServiceValidationError("GX is not ready to resume")
        changed = mode != self.control_mode
        self.control_mode = mode
        if changed and mode == MODE_AUTO and not resume:
            self.calculate_auto_schedule()
        self.record_settings(context)
        await self.async_refresh_operator_control(cancel_recovery=mode in (MODE_OFF, MODE_FORCE_DISCHARGE))
        if self._control.mode != mode and not self._store_load_failed:
            raise ServiceValidationError(self._control.reason or self._control.blocker or "GX control blocked")

        if mode != MODE_OFF:
            consume_resume(self.hass, self.config_entry)

    def gx_notify(self) -> None:
        """A stop is authoritative, including when it interrupts a plan update."""
        if not self._controls_ready or self._shutdown_requested:
            return
        if self._control.latched and self.control_mode != MODE_OFF:
            self.control_mode = MODE_OFF
            self.record_settings(origin="watchdog")
            self._reset_site_estimate()
            self.hass.async_create_task(self.async_request_refresh())

    def _restore_soc_report(self, reading: Reading) -> None:
        stamp = reading.received_at
        if stamp is not None and self._restore_soc_at is not None:
            if stamp < self._restore_soc_at:
                return  # The synchronized history already covered this report.
            # A long plan read can hide expiry even with both channels up.
            if stamp - self._restore_soc_at > REQUIRED_MAX_AGE:
                self._observe_soc(None, None)
        self._restore_soc_at = stamp
        if reading.value is not None:
            self._update_soc_hysteresis(reading.value)

    def gx_replay_soc(self, reports: Iterable[tuple[str, Reading]]) -> None:
        """Observe validated history without using old evidence to authorize a write."""
        if self._shutdown_requested:
            return
        # A charging request must stay eligible throughout restart confirmation.
        self._observe_soc(None, None)
        self._restore_soc_at = None
        settings = self._binding.get("settings")
        # A cutoff still counts after synchronization. A recovery decision needs
        # both readings to have been fresh together when the second one arrived.
        history = Reports(lambda: stamp)
        for path, reading in reports:
            stamp = reading.received_at
            history.readings[path] = reading
            if path == ROLES["soc"].path:
                self._restore_soc_report(reading)
            minimum = history.read("minimum_soc", settings).value if self._recovery_enabled else None
            self._observe_soc(history.read("soc").value, minimum)

    def gx_report(self, path: str, reading: Reading) -> None:
        """Apply each ordered transition before the guard can refresh an older decision."""
        if self._shutdown_requested:
            return
        if path in (ROLES["soc"].path, ROLES["minimum_soc"].path.format(self._binding.get("settings"))):
            # Off and unreadable plans suppress dispatch, never SOC protection.
            if not self._controls_ready or self._store_load_failed:
                if path == ROLES["soc"].path:
                    self._restore_soc_report(reading)
                self._observe_soc(*self._soc_readings())
                return
            if self.control_mode == MODE_OFF and path == ROLES["soc"].path and reading.value is not None:
                self._update_soc_hysteresis(reading.value)
            self.gx_tick()
        elif path == ROLES["battery_power"].path or path.startswith("system/0/Ac/Grid/") or (
            path == ROLES["meter_power"].path.format(self._binding.get("meter"))
        ):
            if self.grid_import_limit_enabled or self.battery_power_control_enabled:
                if (
                    path in _PHASE_PATHS and not self._grid_power_entity
                    and self._binding.get("grid_source") == "phases" and self._binding.get("phase_count") == "3"
                ):
                    self._batch_phase(path)
                self.gx_tick()
        elif path in (
            ROLES["import"].path.format(self._binding.get("meter")),
            ROLES["export"].path.format(self._binding.get("meter")),
        ) and self._controls_ready:
            self.hass.async_create_task(self.async_request_refresh())

    def gx_tick(self) -> None:
        """Refresh protective decisions independently of EPEX planning and HA debounce."""
        if not self._controls_ready or self._shutdown_requested:
            return
        if self._store_load_failed:
            self.hass.async_create_task(self.async_request_refresh())
            return
        self._latest_dispatch = self._dispatch()
        if self.data is not None:
            action, setpoint, calculation, reduced, price = self._latest_dispatch
            self.data = replace(
                self.data,
                **self._control_fields(
                    action, setpoint, calculation, reduced, price is None, self.gx_reading("feed_in").value,
                ),
            )
            self.async_update_listeners()

    def _waiting_for_charge_pair(self) -> bool:
        """Give a small meter adjustment a chance to settle even before the first pair."""
        if self._paired_load is not None:
            return True
        changed = self._battery_baseline_changed_at
        if not self._small_charge_step or changed is None:
            return False
        battery = self._power_report("battery_power")
        grid = self._site_grid_report
        if battery is None or grid is None or grid.watts >= self.max_grid_setpoint:
            return False
        # Before the first pair, wait only while both meters are reporting.
        oldest = min(battery.reported, grid.reported)
        return oldest > changed and timedelta() <= dt_util.utcnow() - oldest <= timedelta(seconds=RAM_REFRESH_SECONDS)

    def _dispatch(self):
        calculation = {}
        price, reduced, action, setpoint = self._step_decide(calculation=calculation)
        if self._grid_charge_paused:
            action = ACTION_IDLE
        now = dt_util.now()
        hold = self.disable_discharge and (
            self.control_mode == MODE_FORCE_CHARGE or (
                self.control_mode in (MODE_MANUAL, MODE_AUTO)
                and active_slot(self._charge_hours, now) and not active_slot(self._pv_charge_hours, now)
            )
        )
        feed = dc_pv = None
        if self.grid_feed_in_control_enabled and price is not None:
            feed = self.reduced_max_grid_feed_in if reduced else self.default_max_grid_feed_in
            if self.control_dc_coupled_feed_in:
                dc_pv = not reduced
        self._control.set_limits(self.idle_setpoint, self.min_grid_setpoint, self.max_grid_setpoint)
        self._ram_action = action
        ram = None if action == ACTION_IDLE and setpoint == self.idle_setpoint else setpoint
        force = (
            self._setpoint_write_pending or self._grid_consumer_clear_pending or self._battery_clear_pending
            or action == ACTION_IDLE or (
                self._battery_feedback is not None and (
                    not self.grid_import_limit_enabled or action != ACTION_CHARGE or self._current_grid_pair
                )
            )
            or action == ACTION_DISCHARGE and self._discharge_solar_only
            or action == ACTION_CHARGE and self.grid_import_limit_enabled
            and self._site_grid_report and self._site_grid_report.watts > self.max_grid_setpoint
        )
        # Refresh the confirmed target while a settled pair is due. Sending
        # meter noise at every refresh would restart the five-second wait.
        confirmed = self._control.confirmed_ram_target
        if (
            not force and action == ACTION_CHARGE and self.grid_import_limit_enabled
            and self._waiting_for_charge_pair()
            and confirmed is not None and 0 < confirmed <= self.max_grid_setpoint and setpoint > 0
            and abs(confirmed - setpoint) <= self.setpoint_deadband
        ):
            ram = confirmed
        targets = Targets(
            ram=ram, feed_in=feed, dc_pv=dc_pv, hold=hold,
            deadband=0 if force else self.setpoint_deadband,
            price_unavailable=self.grid_feed_in_control_enabled and price is None,
        )
        if self.decision_recorder:
            self.decision_recorder.target(action, setpoint, calculation, price, reduced, targets)
        accepted = not self.migration_pending and not self._discharge_release_entity and self._control.select(
            self.control_mode, targets,
        )
        if self.decision_recorder:
            self.decision_recorder.dispatch(action, setpoint, accepted)
        if not accepted:
            self.control_mode = MODE_OFF
            self.record_settings(origin="watchdog" if self._control.latched else "integration")
            return ACTION_IDLE, self.idle_setpoint, None, False, price
        command = self._control.commands.latest.get("ram")
        if command and command.state == "confirmed" and command.value == setpoint:
            self._setpoint_write_pending = False
            # A matching established target needs no extra write when feedback is enabled.
            if self._battery_baseline is None and self._battery_action == action:
                self._battery_baseline_changed_at = dt_util.utcnow()
                self._battery_baseline = command.value
            self._battery_clear_pending = self._grid_consumer_clear_pending = False
        return action, setpoint, calculation, reduced, price

    def _ram_sent(self, previous: float | None, target: int, sent_at: float) -> None:
        """Only use actual bounded sends as the reference for measured feedback."""
        action = ACTION_IDLE if self._control.mode == MODE_OFF else self._ram_action
        now = self.gx_report_time(sent_at)
        if previous is None:
            previous = self._last_applied_setpoint
        if target != previous and (action == ACTION_IDLE or target == 0):
            ramp = None
            if self._last_ram_action == ACTION_IDLE and previous is not None:
                ramp = _PowerRange(previous, previous).including(target)
            self._pending_idle_confirmation = (now, self.grid_power, ramp)
        elif action != ACTION_IDLE and target != 0:
            self._pending_idle_confirmation = None
        self._record_site_command(
            previous, target, action, True, tracking=self.grid_import_limit_enabled,
            charge_power=self.charge_power,
        )
        if self.battery_power_control_enabled and self._battery_action == action:
            if target != self._battery_baseline:
                self._small_charge_step = (
                    action == ACTION_CHARGE and self.grid_import_limit_enabled
                    and self._battery_baseline is not None
                    and abs(target - self._battery_baseline) <= self.setpoint_deadband
                )
                self._battery_baseline_changed_at = now
            self._battery_baseline = target
        self._battery_clear_pending = self._grid_consumer_clear_pending = False
        self._last_ram_action = action
        self._last_applied_setpoint = target
        self._setpoint_write_pending = False

    async def _async_update_data(self) -> ChargeControlData:
        """Serialize event, timer, and direct refreshes with shutdown."""
        try:
            async with self._control_lock:
                return await self._async_control_update()
        finally:
            if (
                self._tariff_save_request is not None and not self._control_lock.locked()
                and not self._tariff_save_in_progress()
            ):
                self._tariff_save_task = self.hass.async_create_task(self._async_persist_tariffs())

    async def _async_control_update(self) -> ChargeControlData:
        """Run slow planning and accounting without owning the GX refresh clock."""
        if self._shutdown_requested or not self._controls_ready:
            return self.data or ChargeControlData()
        if self._store_load_failed and self.hass.loop.time() - self._store_load_attempt >= RAM_REFRESH_SECONDS:
            await self._async_load_schedule()
        self._prepare_tariff_replan()
        self._sample_solar_surplus()
        if self._store_load_failed:
            action, setpoint, calculation, reduced = ACTION_IDLE, self.idle_setpoint, None, False
        else:
            self._latest_dispatch = self._dispatch()
            await self._control.flush()
            # GX reports can supersede this decision while obligations are saved.
            action, setpoint, calculation, reduced, _ = self._latest_dispatch
        price_view = self._step_load_epex_view()
        self._clean_expired_slots()
        if self._tariffs == _configured_tariffs(self.config_entry.data):
            self._update_cost_tracking(price_view.eur_per_kwh, price_view.export_eur_per_kwh)
        snapshot = self._build_snapshot(
            action=action, setpoint=setpoint, price_view=price_view, feed_in_active=reduced,
            applied_feed_in=self.gx_reading("feed_in").value, calculation=calculation,
        )
        self.record_settings(origin="integration")
        return snapshot

    def _step_decide(
        self, *, calculation: dict[str, float] | None = None,
    ) -> tuple[float | None, bool, str, float]:
        """Read the current price, pick an action, and compute the setpoint.

        The current price is read once here (in ct/kWh) so both the
        reduced-mode predicate and ``_apply_grid_feed_in`` see the same
        value in the same tick.
        """
        self._sample_grid_consumer()
        current_price_ct = self._get_current_price_ct()
        settings = self._setpoint_settings()
        is_reduced = settings.is_reduced(current_price_ct)
        previous_action = self._last_published_action
        action = self._determine_action(publish=True)
        self._sample_battery_feedback(action)
        charge_was_paused = self._grid_charge_paused
        self._update_grid_import_limit(action)
        self._setpoint_write_pending |= charge_was_paused != self._grid_charge_paused
        if self.control_mode == MODE_OFF:
            setpoint = settings.idle_setpoint
            if calculation is not None:
                calculation.update(
                    setting_w=setpoint, pv_charge_w=0.0, surplus_w=0.0,
                    grid_consumer_w=0.0, battery_feedback_w=0.0, limits_w=0.0,
                )
        else:
            setpoint = self._compute_setpoint(
                action, is_reduced=is_reduced, calculation=calculation, settings=settings,
                suppress_grid_consumer=self._awaiting_recovery_restore,
            )
            previous = self._last_setpoint_settings
            if previous_action != action:
                self._setpoint_write_pending = True
            elif previous is not None and previous != settings:
                # Evaluate the old tariff on the current market reading so a price
                # fluctuation coinciding with an unrelated edit keeps the deadband.
                old_price = (
                    current_price_ct if previous.export_source == settings.export_source
                    else previous.export_source.current_ct(self.hass)
                )
                old_target = self._compute_setpoint(
                    action, is_reduced=previous.is_reduced(old_price), settings=previous,
                    suppress_grid_consumer=self._awaiting_recovery_restore,
                )
                self._setpoint_write_pending |= old_target != setpoint
        self._last_setpoint_settings = settings
        return current_price_ct, is_reduced, action, setpoint

    def _step_load_epex_view(self) -> EpexPriceView:
        """Read the EPEX state and assemble the today/tomorrow price lists."""
        epex_state = self.hass.states.get(self.epex_spot_entity)
        current_price: float | None = None
        epex_attributes: dict[str, Any] = {}
        if epex_state is not None and epex_state.state not in (
            "unavailable",
            "unknown",
        ):
            try:
                value = float(epex_state.state)
                current_price = value if math.isfinite(value) else None
            except (ValueError, TypeError):
                pass
            epex_attributes = dict(epex_state.attributes)
        buy_ct = self._import_source.current_ct(self.hass)
        same_source = self._import_source == self._export_source
        sell_ct = buy_ct if same_source else self._export_source.current_ct(self.hass)
        buy, sell = self._price_intervals()
        now = dt_util.now()
        _, reference_max = price_reference_bounds(buy, now)
        reference_min, _ = price_reference_bounds(sell, now)
        schedule = self._charge_hours + self._discharge_hours + self._pv_charge_hours
        export_intervals = sell if self.price_formula_configured or not same_source else None
        return EpexPriceView(
            current_price=current_price,
            eur_per_kwh=buy_ct / 100 if buy_ct is not None else None,
            export_eur_per_kwh=sell_ct / 100 if sell_ct is not None else None,
            attributes=epex_attributes,
            prices_today=price_timeline(buy, now.date().isoformat(), schedule, export_intervals),
            prices_tomorrow=price_timeline(buy, (now + timedelta(days=1)).date().isoformat(), schedule, export_intervals),
            price_reference_min=reference_min,
            price_reference_max=reference_max,
        )

    def _build_snapshot(
        self,
        *,
        action: str,
        setpoint: float,
        price_view: EpexPriceView,
        feed_in_active: bool,
        applied_feed_in: float | None,
        calculation: dict[str, float] | None = None,
    ) -> ChargeControlData:
        """Assemble the per-tick ``ChargeControlData`` returned to entities."""
        boundaries = sorted({
            parse_epex_start_time(period[key])
            for period in price_view.prices_today + price_view.prices_tomorrow
            for key in ("start_time", "end_time")
        })

        def public_slots(slots: list[ScheduleSlot]) -> list[dict[str, Any]]:
            result = []
            for start, end in slots:
                splits = [start, *(point for point in boundaries if start < point < end), end]
                result.extend(slot_attributes(slot) for slot in zip(splits, splits[1:]))
            return result

        return ChargeControlData(
            **self._control_fields(
                action, setpoint, calculation, feed_in_active, price_view.export_eur_per_kwh is None, applied_feed_in,
            ),
            charge_hours=public_slots(self._charge_hours),
            discharge_hours=public_slots(self._discharge_hours),
            pv_charge_hours=public_slots(self._pv_charge_hours),
            blocked_charging_hours=list(self._blocked_charging_hours),
            blocked_discharging_hours=list(self._blocked_discharging_hours),
            fixed_plans={
                plan: normalize_fixed_plan(data) for plan, data in self._fixed_plans.items()
            },
            active_fixed_plan=self._active_fixed_plan,
            current_price=price_view.current_price,
            price_reference_min=price_view.price_reference_min,
            price_reference_max=price_view.price_reference_max,
            epex_attributes=price_view.attributes,
            prices_today=price_view.prices_today,
            prices_tomorrow=price_view.prices_tomorrow,
            grid_energy_cost=self.grid_energy_cost,
            grid_energy_revenue=self.grid_energy_revenue,
            grid_energy_import=self.grid_energy_import,
            grid_energy_export=self.grid_energy_export,
            current_price_eur_per_kwh=price_view.eur_per_kwh,
            export_price_eur_per_kwh=price_view.export_eur_per_kwh,
            last_schedule_update=self._last_schedule_update,
            last_cost_update=self._last_cost_update,
            solar_surplus_mean=self._solar_surplus_mean,
            solar_surplus_window_samples=len(self._solar_samples),
        )

    def _control_fields(
        self, action: str, setpoint: float, calculation: dict[str, float] | None,
        feed_in_active: bool, price_unavailable: bool, applied_feed_in: float | None,
    ) -> dict[str, Any]:
        """Keep protective updates and full planning snapshots consistent."""
        scheduled = self.control_mode in (MODE_AUTO, MODE_MANUAL)
        recovery_target = self._soc_recovery_target if scheduled else None
        recovery_pause_reason = self._soc_recovery_pause_reason if scheduled else None
        grid_charge_paused = self._grid_charge_paused
        if recovery_target is not None and recovery_pause_reason is None and grid_charge_paused:
            recovery_pause_reason = self.grid_import_limit_status
        return dict(
            desired_action=ACTION_IDLE if grid_charge_paused else action,
            soc_recovery_target=recovery_target,
            soc_recovery_pause_reason=recovery_pause_reason,
            soc_recovery_paused_by_max_soc=recovery_target is not None and self._charge_blocked_by_soc,
            target_setpoint=setpoint,
            setpoint_calculation=(
                calculation if calculation is not None
                and all(math.isfinite(value) for value in calculation.values())
                else None
            ),
            grid_feed_in_active=feed_in_active,
            grid_feed_in_price_unavailable=self.grid_feed_in_control_enabled and price_unavailable,
            applied_max_grid_feed_in=applied_feed_in,
            discharge_solar_only=self._discharge_solar_only,
            discharge_blocked_by_soc=self._discharge_blocked_by_soc,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def async_setup(self) -> None:
        """Set up event listeners for state changes and time triggers."""
        entities_to_watch = [self.epex_spot_entity]

        if self._export_source.entity_id != self.epex_spot_entity:
            entities_to_watch.append(self._export_source.entity_id)
        if self._grid_consumption_entity is not None:
            entities_to_watch.append(self._grid_consumption_entity)
        if self._grid_feed_in_energy_entity is not None:
            entities_to_watch.append(self._grid_feed_in_energy_entity)
        if self._solar_surplus_entity is not None:
            entities_to_watch.append(self._solar_surplus_entity)
        @callback
        def _state_changed(event: Any) -> None:
            """Re-evaluate immediately on a price change, then rebuild the view."""
            self.gx_tick()
            self.hass.async_create_task(self.async_request_refresh())

        self._unsub_listeners.append(
            async_track_state_change_event(
                self.hass, entities_to_watch, _state_changed
            )
        )
        self._listen_grid_consumer()
        self._listen_battery_power()

        # Every minute, re-evaluate (catches hour boundaries)
        @callback
        def _minute_tick(_now: datetime) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        self._unsub_listeners.append(
            async_track_time_change(self.hass, _minute_tick, second=0)
        )

        # At each configured replan hour (default 18:00) — clean expired
        # slots, recalculate auto schedule (if auto mode), or reset manual
        # hours (if manual mode). The listener is (re)installed via
        # set_replan_hours(); here we just do the first install.
        self._install_replan_listener()

        # Initial data
        self.data = ChargeControlData()

        async def _stop(_event: Any) -> None:
            await self.async_shutdown()

        self._unsub_listeners.append(
            self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _stop)
        )

        # Restore the plan before enabling saves or applying a tariff edit.
        # Ordinary restarts keep the stored schedule.
        async with self._control_lock:
            replan = await self._async_load_schedule()
        if self._shutdown_requested:
            return

        if (
            self._awaiting_migration_choice or self.legacy_release_entity or replan
            or self.import_configured or self.export_configured or self._solar_surplus_entity
        ):
            # Publish restored plans and meter baselines before the first post-setup report.
            await self.async_refresh()
        else:
            await self.async_request_refresh()
        if self._shutdown_requested:
            return

        # From this point on, public mutators are allowed to write to
        # the Store again. Set last so a race between any
        # ``hass.async_create_task`` save scheduled during
        # ``forward_entry_setups`` and the load above cannot clobber
        # the restored state.
        self._suspend_save = False

        # Cached forecast reads must never delay control or schedule restoration.
        await self.forecast_coordinator.async_setup()

    async def async_shutdown(self) -> None:
        """Drain actuation and accepted saves before a replacement can start."""
        self._suspend_save = True
        await super().async_shutdown()
        self._control.ram_sent = None
        self._end_phase_batch()
        self._clear_grid_consumer_offset()
        self._reset_battery_feedback()
        if self._battery_unsub is not None:
            self._battery_unsub()
            self._battery_unsub = None
        if self._grid_consumer_unsub is not None:
            self._grid_consumer_unsub()
            self._grid_consumer_unsub = None
        if self._replan_unsub is not None:
            self._replan_unsub()
            self._replan_unsub = None
        for unsub in self._unsub_listeners:
            unsub()
        self._unsub_listeners.clear()

        await self.forecast_coordinator.async_shutdown()
        async with self._debounced_refresh.async_lock():
            async with self._control_lock:

                if self._store_load_failed:
                    await self._async_restore_schedule()
                if self._plan_store_ready:
                    self._observe_soc(*self._soc_readings())
                    self._update_recovery_checkpoint()

        await asyncio.gather(*self._schedule_save_tasks)
        if self._soc_recovery_dirty and self._plan_store_ready:
            await self._async_save_schedule(verify=True)
        if self._tariff_save_task is not None:
            await self._tariff_save_task
