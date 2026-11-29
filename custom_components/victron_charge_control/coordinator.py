"""Data update coordinator for Victron Charge Control.

Runs the decision engine every 60 seconds and whenever relevant entities change.
Manages the schedule (charge/discharge hours) and computes the target setpoint.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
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
    CONF_AC_GRID_SETPOINT_ENTITY,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_DC_COUPLED_PV_FEED_IN_ENTITY,
    CONF_EPEX_SPOT_ENTITY,
    CONF_EPEX_EXPORT_ENTITY,
    CONF_IMPORT_PRICE_FORMULA,
    CONF_EXPORT_PRICE_FORMULA,
    CONF_GRID_CONSUMPTION_ENTITY,
    CONF_GRID_CONSUMER_ENTITY,
    CONF_GRID_FEED_IN_ENERGY_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_GRID_SETPOINT_ENTITY,
    CONF_MAX_GRID_FEED_IN_ENTITY,
    CONF_MAX_DISCHARGE_POWER_ENTITY,
    CONF_PAIR_WINDOW_SECONDS,
    CONF_SAFETY_STARTUP_GRACE_SECONDS,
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
    DEFAULT_PAIR_WINDOW_SECONDS,
    DEFAULT_PV_CHARGE_SHARE,
    DEFAULT_REDUCED_GRID_FEED_IN,
    DEFAULT_REPLAN_HOURS,
    DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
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
    PAIR_WINDOW_CHOICES,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
    UPDATE_INTERVAL_SECONDS,
    RAM_REFRESH_SECONDS,
)

from .solar import sample_solar_surplus
from .peak_budget import PeakBudget
from .epex import (
    EpexSource,
    PriceInterval,
    extract_price_ct,
    find_epex_data,
    get_battery_soc,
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
    DebounceState,
    DecisionState,
    SocHysteresisState,
    compute_setpoint as decision_compute_setpoint,
    determine_action as decision_determine_action,
    resolve_published_action as decision_resolve_published_action,
    update_soc_hysteresis as decision_update_soc_hysteresis,
)
from .actuation import (
    apply_discharge_limit,
    discharge_limit_available,
    apply_dc_coupled_feed_in as actuation_apply_dc_coupled_feed_in,
    apply_grid_feed_in as actuation_apply_grid_feed_in,
    apply_setpoint as actuation_apply_setpoint,
    is_reduced_feed_in_mode as actuation_is_reduced_feed_in_mode,
)
from .safety import get_unsafe_entities, is_in_startup_grace
from .planning import calculate_auto_schedule as planning_calculate_auto_schedule
from .forecast import SolcastForecastCoordinator

_LOGGER = logging.getLogger(__name__)

SOC_SETTINGS = ("min_soc", "target_soc", "max_soc")
METER_MAX_AGE = timedelta(seconds=120)
PAIR_HOLD = timedelta(seconds=2 * RAM_REFRESH_SECONDS)
GRID_TARGET_TOLERANCE_W = 10

type _TariffSaveRequest = tuple[Mapping[str, Any], dict[str, list[str]] | None]


def _configured_tariffs(data: Mapping[str, Any]) -> dict[str, list[str]]:
    """Represent the effective market sources and formulas in the schedule Store."""
    buy = data[CONF_EPEX_SPOT_ENTITY]
    return {
        "import": [buy, data.get(CONF_IMPORT_PRICE_FORMULA) or ""],
        "export": [
            data.get(CONF_EPEX_EXPORT_ENTITY) or buy, data.get(CONF_EXPORT_PRICE_FORMULA) or "",
        ],
    }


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
    target_setpoint: float | None = 0.0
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
    reserve_intervention: str = "none"
    peak_allowance_w: float | None = None
    peak_control_status: str = "disabled"
    peak_control_reason: str | None = None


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

        self.forecast_coordinator = SolcastForecastCoordinator(hass, entry)

        # --- Entity references from config ---
        self._battery_soc_entity: str = entry.data[CONF_BATTERY_SOC_ENTITY]
        self._grid_setpoint_entity: str = entry.data[CONF_GRID_SETPOINT_ENTITY]
        self._ac_grid_setpoint_entity: str = entry.data[CONF_AC_GRID_SETPOINT_ENTITY]
        self._set_price_sources(entry.data)
        self._planned_tariffs: dict[str, list[str]] | None = None
        self._tariff_save_failed = False
        self._tariff_save_request: _TariffSaveRequest | None = None
        self._tariff_save_task: asyncio.Task[None] | None = None
        self._discharge_save_deferred = False
        self._max_grid_feed_in_entity: str = entry.data[CONF_MAX_GRID_FEED_IN_ENTITY]
        self._max_discharge_power_entity: str | None = entry.data.get(
            CONF_MAX_DISCHARGE_POWER_ENTITY
        ) or None
        self.disable_discharge = False
        self._discharge_release_entity: str | None = None
        self._discharge_release_pending = False
        self._discharge_may_be_applied = False
        self._discharge_last_attempt: tuple[str, int, float] | None = None
        self._discharge_storage_ready = False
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
        self._dc_coupled_pv_feed_in_entity: str | None = (
            entry.data.get(CONF_DC_COUPLED_PV_FEED_IN_ENTITY) or None
        )
        self._grid_consumer_entity: str | None = (
            entry.data.get(CONF_GRID_CONSUMER_ENTITY) or None
        )
        self.grid_power_entity: str | None = entry.data.get(CONF_GRID_POWER_ENTITY) or None
        self.pair_window_seconds = PAIR_WINDOW_CHOICES.get(
            str(entry.options.get(CONF_PAIR_WINDOW_SECONDS)), DEFAULT_PAIR_WINDOW_SECONDS,
        )
        self._peak_budget = PeakBudget(max_sample_age=METER_MAX_AGE)
        self._peak_reports: dict[str, tuple[datetime | None, float | None, Any]] = {}
        self._pair_times: tuple[datetime, datetime] | None = None
        self._pair_watts: tuple[float, float] | None = None
        self._pair_demand: float | None = None
        self._pair_wait_since: datetime | None = None
        self._held_exact_demand: tuple[float, datetime] | None = None
        self._reserve_report_times: dict[str, datetime] = {}
        self._reserve_invalid_times: dict[str, datetime] = {}
        self._solar_contradicted_at: datetime | None = None
        self._verified_site_surplus: tuple[datetime, float] | None = None
        self._solar_report: tuple[datetime, float] | None = None
        self._solar_revised_at: datetime | None = None
        self._net_demand: float | None = None
        self._net_min_demand: float | None = None
        self._ram_changed_at: datetime | None = None
        self._ramp_grid: tuple[datetime, float, float | None] | None = None
        self._steady_battery: tuple[float, datetime, datetime] | None = None
        self._pair_min_demand: float | None = None
        self._reserve_grid_target: float | None = None
        self._peak_control_status = "disabled"
        self._peak_control_reason: str | None = None
        self._recover_grid_after: datetime | None = None
        self._peak_min_soc_blocked = True
        self._reserve_intervention = "none"
        self._applied_intervention = "none"
        self._applied_reserve = False
        self._applied_action = ACTION_IDLE
        self._peak_allowance: float | None = None
        self._grid_power_unsub: Any = None
        self._grid_consumer_enabled = False
        self._grid_consumer_offset = 0.0
        self._grid_consumer_timer: Any = None
        self._grid_consumer_unsub: Any = None
        self._grid_consumer_generation = 0
        self._grid_consumer_clear_pending = False
        self._grid_consumer_may_be_applied = False
        self._control_ready = False
        self._battery_power_entity: str | None = entry.data.get(CONF_BATTERY_POWER_ENTITY) or None
        self._battery_power_control_enabled = False
        self._battery_feedback_status = "disabled"
        self._battery_feedback: tuple[float, float] | None = None
        self._battery_action: str | None = None
        self._battery_baseline: float | None = None
        self._battery_report_after: datetime | None = None
        self._battery_last_report: datetime | None = None
        self._battery_next_sample: datetime | None = None
        self._battery_target: float | None = None
        self._battery_generation = 0
        self._battery_clear_pending = False
        self._battery_unsub: Any = None

        # --- Configurable parameters (modified by number/select/switch entities) ---
        self._control_mode: str = MODE_OFF
        self.charge_allowed: bool = True
        self.discharge_allowed: bool = True
        self.min_soc: float = DEFAULT_MIN_SOC
        self.max_soc: float = DEFAULT_MAX_SOC
        self.target_soc: float = 50.0
        self.peak_import_limit: float = 0.0
        self.confirmed_soc_settings: set[str] = set()
        self._target_soc_mode = False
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
        self._last_applied_feed_in: float | None = None

        # --- DC coupled PV feed-in control ---
        # When enabled, the linked external switch is driven ON (normal
        # mode) / OFF (reduced mode) in lock-step with the grid feed-in
        # reduced-mode predicate. Inert unless both this feature and
        # ``grid_feed_in_control_enabled`` are on, and the integration is
        # not in MODE_OFF. ``_last_applied_dc_feed_in_state`` dedups
        # redundant switch.turn_on/off calls across ticks.
        self.control_dc_coupled_feed_in: bool = False
        self._last_applied_dc_feed_in_state: bool | None = None

        # --- Cost tracking from cumulative kWh meters ---
        self._last_grid_consumption_kwh: float | None = None
        self._last_grid_feed_in_kwh: float | None = None
        self.last_grid_consumption_unit: str | None = None
        self.last_grid_feed_in_unit: str | None = None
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
        self._last_ram_write: float | None = None
        self._last_applied_permanent: float | None = None
        self._last_permanent_write: float | None = None
        self._permanent_waiting_readback = False
        self._idle_correction_pending = True
        self._ram_refresh_due = False
        self._ram_timer: Any = None
        self._control_lock = asyncio.Lock()

        # --- Last schedule update timestamp ---
        self._last_schedule_update: datetime | None = None

        # --- Action-change debounce ---
        # The decision engine is re-evaluated on every coordinator tick
        # (~60s) and on every relevant entity change. A single noisy SOC
        # reading can briefly flip _determine_action() to a different
        # value, which would otherwise cause the grid setpoint and the
        # dashboard's desired_action badge to flap in lock-step with the
        # sensor jitter. To absorb those transient flips, a new action
        # must persist for at least action_confirm_seconds before it is
        # published and applied; the previous action continues to be
        # reported in the meantime.
        # ``_last_published_action`` starts as None so the very first
        # decision is published immediately rather than being held back
        # for action_confirm_seconds.
        self.action_confirm_seconds: float = DEFAULT_ACTION_CONFIRM_SECONDS
        self._last_published_action: str | None = None
        self._pending_action: str | None = None
        self._pending_action_since: datetime | None = None

        # --- Safety watchdog startup grace period ---
        # On HA startup the first coordinator refresh typically runs before
        # the upstream Victron / EPEX integrations have published a real
        # state. Without a grace window the safety watchdog would see
        # ``"unavailable"`` and spuriously switch the system to OFF on
        # every restart. The deadline is cleared early on the first tick
        # where all critical entities report a real state, so a healthy
        # startup exits the grace period almost immediately. The grace
        # period length is user-configurable via the options flow.
        grace_seconds: int = int(
            entry.options.get(
                CONF_SAFETY_STARTUP_GRACE_SECONDS,
                DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
            )
        )
        self.safety_startup_grace_seconds: int = grace_seconds
        self._safety_startup_deadline: datetime | None = (
            dt_util.now() + timedelta(seconds=grace_seconds)
        ) if grace_seconds > 0 else None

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
            hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}"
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
        self._suspend_save: bool = True
        self._schedule_save_tasks: set[asyncio.Task[bool]] = set()

    # ------------------------------------------------------------------
    # Properties for entity access
    # ------------------------------------------------------------------

    @property
    def control_mode(self) -> str:
        return self._control_mode

    @control_mode.setter
    def control_mode(self, mode: str) -> None:
        if mode != self._control_mode:
            self._reset_battery_feedback()
            if mode == MODE_OFF:
                self._peak_min_soc_blocked = True
        self._control_mode = mode
        self._sample_grid_consumer()

    @property
    def battery_power_entity(self) -> str | None:
        return self._battery_power_entity

    @property
    def battery_power_control_enabled(self) -> bool:
        return self._battery_power_control_enabled

    @battery_power_control_enabled.setter
    def battery_power_control_enabled(self, enabled: bool) -> None:
        enabled = enabled and self._battery_power_entity is not None
        if enabled != self._battery_power_control_enabled:
            self._battery_power_control_enabled = enabled
            self._reset_battery_feedback()
        self._battery_feedback_status = "waiting" if enabled else "disabled"

    @property
    def battery_power(self) -> float | None:
        """Read fresh, signed battery watts; reports, not value changes, define age."""
        return self._live_power(self._battery_power_entity)[1]

    @staticmethod
    def _power_value(state: Any) -> tuple[str, float | None]:
        """Normalize signed power without assigning it a new timestamp."""
        if state is None or state.state in ("unknown", "unavailable"):
            return "missing", None
        unit = state.attributes.get("unit_of_measurement")
        if unit not in ("W", "kW") or state.attributes.get("device_class") not in (None, "power"):
            return "invalid", None
        try:
            power = float(state.state)
        except (ValueError, TypeError, OverflowError):
            return "invalid", None
        if unit == "kW":
            power *= 1000
        if not math.isfinite(power):
            return "invalid", None
        return "ready", power

    def _live_power(self, entity_id: str | None) -> tuple[str, float | None]:
        """Read fresh signed power, distinguishing invalid and aged reports."""
        state = self.hass.states.get(entity_id) if entity_id else None
        return self._fresh_power(state)

    def _fresh_power(self, state: Any) -> tuple[str, float | None]:
        status, power = self._power_value(state)
        if power is None:
            return status, None
        reported = getattr(state, "last_reported", None)
        if not isinstance(reported, datetime) or reported.tzinfo is None:
            return "invalid", None
        age = dt_util.utcnow() - reported
        if age < timedelta(0):
            return "invalid", None
        if age > METER_MAX_AGE:
            return "stale", None
        return "ready", power

    def valid_target_soc(self, **changes: float) -> bool:
        """Check the proposed reserve and bounds together."""
        return (
            0 <= changes.get("min_soc", self.min_soc)
            < changes.get("target_soc", self.target_soc)
            < changes.get("max_soc", self.max_soc) <= 100
        )

    @property
    def target_soc_mode(self) -> bool:
        return self._target_soc_mode

    @target_soc_mode.setter
    def target_soc_mode(self, enabled: bool) -> None:
        if enabled and not self._target_soc_mode:
            if self.grid_power_entity is None:
                raise ServiceValidationError("Configure a whole-site Grid Power sensor first")
            if not self.valid_target_soc():
                raise ServiceValidationError("Target SOC must be between Min SOC and Max SOC")
            # A fresh enable accepts the three displayed settings, including defaults.
            self.confirmed_soc_settings.update(SOC_SETTINGS)
        self._set_target_soc_mode(enabled)

    def _set_target_soc_mode(self, enabled: bool) -> None:
        previous_solar = self.solar_surplus_entity
        if enabled != self._target_soc_mode:
            self._peak_min_soc_blocked = True
        self._target_soc_mode = enabled
        if previous_solar != self.solar_surplus_entity:
            self._clear_solar_history()
            self._clear_grid_consumer_offset()

    def restore_target_soc_mode(self, enabled: bool, saved_settings: Any = None) -> None:
        """Restore the owner's intent before control starts, regardless of platform order."""
        if enabled and isinstance(saved_settings, Mapping):
            # Use the switch's last settings when a number was disabled or failed to restore.
            for key in SOC_SETTINGS:
                value = saved_settings.get(key)
                if (
                    key not in self.confirmed_soc_settings
                    and type(value) in (int, float) and 0 <= value <= 100
                ):
                    setattr(self, key, value)
                    self.confirmed_soc_settings.add(key)
        self._set_target_soc_mode(enabled)

    @property
    def _reserve_ready(self) -> bool:
        return "target_soc" in self.confirmed_soc_settings and self.valid_target_soc()

    @property
    def target_soc_status(self) -> str:
        if not self.target_soc_mode:
            return "disabled"
        if not self._reserve_ready:
            return "invalid_bounds"
        status, _ = self._reserve_power(self.grid_power_entity)
        return "invalid" if status == "out_of_order" else status

    @property
    def _grid_charge_paused(self) -> bool:
        return self.target_soc_mode and (
            self.target_soc_status != "ready" or self._peak_control_reason in ("allowance_unavailable", "grid_delayed")
        )

    @callback
    def _listen_grid_power(self) -> None:
        if self._grid_power_unsub is not None:
            self._grid_power_unsub()
            self._grid_power_unsub = None
        if self.grid_power_entity is None or self._shutdown_requested:
            return

        @callback
        def _changed(event: Any) -> None:
            # Capture changed reports even while the control lock is busy or the mode is off.
            self._observe_peak_meters(event)
            if self.target_soc_mode:
                if event and event.data["entity_id"] == self.grid_power_entity:
                    self._record_reserve_power(self.grid_power_entity, event.data["new_state"])
                self.hass.async_create_task(self.async_request_refresh())

        entities = [self.grid_power_entity]
        if self.grid_consumption_entity and self.grid_consumption_entity != self.grid_power_entity:
            entities.append(self.grid_consumption_entity)
        self._grid_power_unsub = async_track_state_change_event(
            self.hass, entities, _changed
        )

    def _observe_peak_meters(self, event: Any = None) -> None:
        if not self.grid_power_entity:
            return
        now = dt_util.utcnow()
        reports = []
        for entity, units, observe in (
            (self.grid_power_entity, ("W", "kW"), self._peak_budget.observe_power),
            (self.grid_consumption_entity, ("Wh", "kWh"), self._peak_budget.observe_import),
        ):
            if not entity:
                continue
            cumulative = units[0] == "Wh"
            if cumulative and entity == self.grid_power_entity:
                continue
            if event is not None and event.data["entity_id"] == entity:
                state = event.data["new_state"]
            else:
                state = self.hass.states.get(entity)
            stamp = getattr(state, "last_reported", None)
            value = None
            if isinstance(stamp, datetime) and stamp.tzinfo and stamp <= now:
                unit = state.attributes.get("unit_of_measurement")
                if not cumulative:
                    _, value = self._power_value(state)
                elif (
                    unit in units and state.attributes.get("device_class") in (None, "energy")
                    and state.attributes.get("state_class") in (None, "total", "total_increasing")
                ):
                    try:
                        watts_or_wh = float(state.state) * (1000 if unit == units[1] else 1)
                        if math.isfinite(watts_or_wh):
                            value = watts_or_wh
                    except (ValueError, TypeError, OverflowError):
                        pass
            else:
                stamp = None
            reset = state.attributes.get("last_reset") if cumulative and state else None
            sample = (stamp, value, reset)
            if entity not in self._peak_reports and value is None:
                continue  # There is no prior reading to invalidate.
            previous = self._peak_reports.get(entity)
            if previous and previous[0] and stamp and stamp < previous[0]:
                continue
            if previous != sample:
                self._peak_reports[entity] = sample
                reports.append((stamp or now, observe, value, previous is not None and reset != previous[2]))
        for stamp, observe, value, baseline_changed in sorted(reports, key=lambda report: report[0]):
            if baseline_changed:
                self._peak_budget.reset_import_anchor()
            observe(dt_util.as_local(stamp), value)

    @property
    def battery_feedback_status(self) -> str:
        return self._battery_feedback_status

    @callback
    def _reset_battery_feedback(self) -> None:
        """Discard sampled corrections and fence writes already in progress."""
        self._battery_clear_pending |= self._battery_feedback is not None
        self._battery_generation += 1
        self._battery_feedback = None
        self._battery_action = None
        self._battery_baseline = None
        self._battery_report_after = None
        self._battery_last_report = None
        self._battery_next_sample = None
        self._battery_target = None

    def _sample_battery_feedback(self, action: str) -> None:
        eligible = (
            self.battery_power_control_enabled and self.control_mode != MODE_OFF
            and (
                (action == ACTION_CHARGE and not self._grid_charge_paused)
                or (action == ACTION_DISCHARGE and not self._discharge_solar_only)
            )
        )
        context = action if eligible else None
        if context != self._battery_action:
            self._reset_battery_feedback()
            self._battery_action = context
        if not eligible:
            self._battery_feedback_status = "inactive" if self.battery_power_control_enabled else "disabled"
            return
        power = self.battery_power
        if power is None:
            if self._battery_feedback_status != "fallback":
                self._reset_battery_feedback()
                self._battery_action = context
            self._battery_feedback_status = "fallback"
            return
        self._battery_feedback_status = "active" if self._battery_feedback is not None else "waiting"
        if self._battery_baseline is None:
            return
        # Retry an unconfirmed target before accepting a newer measurement.
        if self._battery_target is not None and self._battery_target != self._battery_baseline:
            return
        now = dt_util.utcnow()
        reported = self.hass.states.get(self._battery_power_entity).last_reported
        if (
            (self._battery_last_report is not None and reported <= self._battery_last_report)
            or (self._battery_report_after is not None and reported < self._battery_report_after)
            or (self._battery_next_sample is not None and now < self._battery_next_sample)
        ):
            return
        self._battery_feedback = (self._battery_baseline, power)
        self._battery_last_report = reported
        self._battery_next_sample = now + timedelta(seconds=RAM_REFRESH_SECONDS)
        self._battery_feedback_status = "active"

    @callback
    def _listen_battery_power(self) -> None:
        if self._battery_unsub is not None:
            self._battery_unsub()
            self._battery_unsub = None
        if self._battery_power_entity is None or self._shutdown_requested:
            return

        @callback
        def _changed(event: Any) -> None:
            # Valid reports are sampled by the existing five-second control loop.
            if event and self.target_soc_mode:
                self._record_reserve_power(self.battery_power_entity, event.data["new_state"])
            if self.battery_power_control_enabled and self.battery_power is None:
                self._reset_battery_feedback()
                self.hass.async_create_task(self.async_request_refresh())
            elif self.target_soc_mode:
                self.hass.async_create_task(self.async_request_refresh())
            self.async_update_listeners()

        self._battery_unsub = async_track_state_change_event(
            self.hass, [self._battery_power_entity], _changed
        )

    @property
    def max_discharge_power_entity(self) -> str | None:
        return self._max_discharge_power_entity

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
        if self._grid_charge_paused:
            return None
        power = self.grid_consumer_power
        if power is None or self.solar_surplus_entity is None:
            return power
        state = self.hass.states.get(self.solar_surplus_entity)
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
        if not self._control_ready:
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
    def battery_soc_entity(self) -> str:
        return self._battery_soc_entity

    @property
    def grid_setpoint_entity(self) -> str:
        return self._grid_setpoint_entity

    @property
    def ac_grid_setpoint_entity(self) -> str:
        return self._ac_grid_setpoint_entity

    @property
    def epex_spot_entity(self) -> str:
        return self._import_source.entity_id

    @property
    def price_formula_configured(self) -> bool:
        return bool(self._import_source.formula.strip() or self._export_source.formula.strip())

    @property
    def max_grid_feed_in_entity(self) -> str:
        return self._max_grid_feed_in_entity

    @property
    def grid_consumption_entity(self) -> str | None:
        return self._grid_consumption_entity

    @property
    def grid_feed_in_energy_entity(self) -> str | None:
        return self._grid_feed_in_energy_entity

    @property
    def solar_surplus_entity(self) -> str | None:
        if self.target_soc_mode and self._solar_surplus_entity == self.grid_power_entity:
            return None
        return self._solar_surplus_entity

    @property
    def dc_coupled_pv_feed_in_entity(self) -> str | None:
        return self._dc_coupled_pv_feed_in_entity

    @property
    def grid_energy_cost(self) -> float | None:
        if (
            self._grid_consumption_entity is None
            and self._grid_feed_in_energy_entity is None
        ):
            return None
        return self._grid_energy_cost

    @property
    def grid_energy_revenue(self) -> float | None:
        if (
            self._grid_consumption_entity is None
            and self._grid_feed_in_energy_entity is None
        ):
            return None
        return self._grid_energy_revenue

    @property
    def grid_energy_import(self) -> float | None:
        if (
            self._grid_consumption_entity is None
            and self._grid_feed_in_energy_entity is None
        ):
            return None
        return self._grid_energy_import

    @property
    def grid_energy_export(self) -> float | None:
        if (
            self._grid_consumption_entity is None
            and self._grid_feed_in_energy_entity is None
        ):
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
        previous_solar = self.solar_surplus_entity
        previous_grid = self.grid_power_entity
        previous_battery = self.battery_power_entity
        grid_power_entity = data.get(CONF_GRID_POWER_ENTITY) or None
        grid_power_changed = grid_power_entity != self.grid_power_entity
        consumption_entity = data.get(CONF_GRID_CONSUMPTION_ENTITY) or None
        meter_changed = grid_power_changed or (
            grid_power_entity is not None and consumption_entity != self._grid_consumption_entity
        )
        self.grid_power_entity = grid_power_entity
        if grid_power_changed:
            self._peak_budget = PeakBudget(max_sample_age=METER_MAX_AGE)
            self._peak_reports.clear()
            self._recover_grid_after = None
        elif meter_changed:
            self._peak_budget.reset_import_anchor()
            if self._grid_consumption_entity and self._grid_consumption_entity != grid_power_entity:
                self._peak_reports.pop(self._grid_consumption_entity, None)
        if consumption_entity != self._grid_consumption_entity:
            self._last_grid_consumption_kwh = self.last_grid_consumption_unit = None
        self._grid_consumption_entity = consumption_entity
        if meter_changed:
            self._listen_grid_power()
        battery_entity = data.get(CONF_BATTERY_POWER_ENTITY) or None
        battery_changed = (
            battery_entity != self._battery_power_entity
            or data[CONF_AC_GRID_SETPOINT_ENTITY] != self._ac_grid_setpoint_entity
        )
        if battery_changed:
            self._reset_battery_feedback()
            self._battery_power_entity = battery_entity
            if battery_entity is None:
                self._battery_power_control_enabled = False
            self._listen_battery_power()
        if grid_power_changed or battery_changed:
            for old, new in ((previous_grid, grid_power_entity), (previous_battery, battery_entity)):
                if old is not None and old != new:
                    self._reserve_report_times.pop(old, None)
                    self._reserve_invalid_times.pop(old, None)
            self._pair_times = None
            self._pair_watts = None
            self._pair_demand = None
            self._pair_wait_since = None
            self._held_exact_demand = None
            self._ram_changed_at = None
            self._ramp_grid = None
            self._steady_battery = None
            self._pair_min_demand = None
            if self._ac_grid_setpoint_entity != data[CONF_AC_GRID_SETPOINT_ENTITY]:
                self._last_applied_setpoint = None
                self._applied_intervention = "none"
                self._applied_reserve = False
                self._applied_action = ACTION_IDLE
        self._battery_soc_entity = data[CONF_BATTERY_SOC_ENTITY]
        self._grid_setpoint_entity = data[CONF_GRID_SETPOINT_ENTITY]
        self._ac_grid_setpoint_entity = data[CONF_AC_GRID_SETPOINT_ENTITY]
        self._set_price_sources(data)
        self._max_grid_feed_in_entity = data[CONF_MAX_GRID_FEED_IN_ENTITY]
        discharge_entity = data.get(CONF_MAX_DISCHARGE_POWER_ENTITY) or None
        discharge_changed = discharge_entity != self._max_discharge_power_entity
        if discharge_changed:
            self._max_discharge_power_entity = discharge_entity
            if discharge_entity is None:
                self.disable_discharge = False
        export_entity = data.get(CONF_GRID_FEED_IN_ENERGY_ENTITY) or None
        if export_entity != self._grid_feed_in_energy_entity:
            self._last_grid_feed_in_kwh = self.last_grid_feed_in_unit = None
        self._grid_feed_in_energy_entity = export_entity
        solar_entity = data.get(CONF_SOLAR_SURPLUS_ENTITY) or None
        self._dc_coupled_pv_feed_in_entity = (
            data.get(CONF_DC_COUPLED_PV_FEED_IN_ENTITY) or None
        )
        consumer_entity = data.get(CONF_GRID_CONSUMER_ENTITY) or None
        consumer_changed = (
            consumer_entity != self._grid_consumer_entity or solar_entity != self._solar_surplus_entity
        )
        self._solar_surplus_entity = solar_entity
        solar_changed = previous_solar != self.solar_surplus_entity
        if solar_changed:
            self._clear_solar_history()
            if previous_solar:
                self._reserve_report_times.pop(previous_solar, None)
                self._reserve_invalid_times.pop(previous_solar, None)
        if consumer_changed or solar_changed:
            self._clear_grid_consumer_offset()
            self._grid_consumer_entity = consumer_entity
            if consumer_entity is None:
                self._grid_consumer_enabled = False
            self._listen_grid_consumer()
            self._sample_grid_consumer()
        if battery_changed or meter_changed or discharge_changed or consumer_changed:
            self.hass.async_create_task(self.async_request_refresh())

    def restore_cost_state(
        self,
        tracker: str,
        total: float | None,
        last_update: datetime | None = None,
        last_grid_consumption_kwh: float | None = None,
        last_grid_feed_in_kwh: float | None = None,
        import_unit: str | None = None,
        export_unit: str | None = None,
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
            self.last_grid_consumption_unit = import_unit

        if last_grid_feed_in_kwh is not None:
            self._last_grid_feed_in_kwh = last_grid_feed_in_kwh
            self.last_grid_feed_in_unit = export_unit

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
        import_unit: str | None = None,
        export_unit: str | None = None,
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
            self.last_grid_consumption_unit = import_unit

        if last_grid_feed_in_kwh is not None:
            self._last_grid_feed_in_kwh = last_grid_feed_in_kwh
            self.last_grid_feed_in_unit = export_unit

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

    def set_charge_hours(self, slots: list[ScheduleSlot]) -> None:
        """Set charge hours (date-aware) and trigger update."""
        self._charge_hours = set_charge_slots(slots)
        if self._fixed_plan_base_snapshot is not None:
            self._fixed_plan_base_snapshot = (
                list(self._charge_hours), *self._fixed_plan_base_snapshot[1:]
            )
        self._last_schedule_update = dt_util.now()
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def set_discharge_hours(self, slots: list[ScheduleSlot]) -> None:
        """Set discharge hours (date-aware) and trigger update."""
        self._discharge_hours = set_discharge_slots(slots)
        if self._fixed_plan_base_snapshot is not None:
            self._fixed_plan_base_snapshot = (
                self._fixed_plan_base_snapshot[0], list(self._discharge_hours),
                self._fixed_plan_base_snapshot[2],
            )
        self._last_schedule_update = dt_util.now()
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def set_blocked_charging_hours(self, hours: list[int]) -> None:
        """Set blocked charging hours (recurring daily) and trigger update."""
        self._blocked_charging_hours = normalize_blocked_hours(hours)
        self._last_schedule_update = dt_util.now()
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def set_blocked_discharging_hours(self, hours: list[int]) -> None:
        """Set blocked discharging hours (recurring daily) and trigger update."""
        self._blocked_discharging_hours = normalize_blocked_hours(hours)
        self._last_schedule_update = dt_util.now()
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def set_replan_hours(self, hours: list[int]) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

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

    def set_fixed_plan_hour(self, plan: int, hour: int, action: str) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def set_fixed_plan_name(self, plan: int, name: str) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def add_fixed_plan(self) -> int | None:
        """Create a new empty fixed plan and return its number (None at cap)."""
        if len(self._fixed_plans) >= MAX_FIXED_PLANS:
            _LOGGER.warning("Fixed plan cap of %d reached", MAX_FIXED_PLANS)
            return None
        for number in range(1, MAX_FIXED_PLANS + 1):
            if number not in self._fixed_plans:
                self._fixed_plans[number] = self._empty_fixed_plan()
                self._async_schedule_save()
                self.hass.async_create_task(self.async_request_refresh())
                return number
        return None

    def remove_fixed_plan(self, plan: int) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def set_active_fixed_plan(self, plan: int | None) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def toggle_hour(self, hour: int, date_str: str | None = None) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def set_hour_action(self, hour: int, action: str, date_str: str | None = None) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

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

    async def async_set_tariff(self, key: str, formula: str) -> None:
        """Commit a validated tariff between control ticks and publish it now."""
        async with self._control_lock:
            data = dict(self.config_entry.data)
            if formula == data.get(key, ""):
                return
            if formula:
                data[key] = formula
            else:
                data.pop(key, None)
            if self.control_mode == MODE_AUTO:
                data[CONF_REPLAN_TARIFFS] = True
            self.hass.config_entries.async_update_entry(self.config_entry, data=data)
            self._set_price_sources(data)
        await self.async_refresh()

    def _source_slots(self) -> list[ScheduleSlot]:
        buy, sell = self._price_intervals()
        return sort_slots([item.slot for item in buy + sell])

    def set_slot_action(self, start_time: str, action: str) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

    def clear_schedule(self) -> None:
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
        self._async_schedule_save()
        self.hass.async_create_task(self.async_request_refresh())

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

    async def _async_save_schedule(
        self, *, verify: bool = False, tariff_request: _TariffSaveRequest | None = None,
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
            payload["discharge_release_entity"] = self._discharge_release_entity
            if self._planned_tariffs is not None:
                payload["auto_plan_tariffs"] = self._planned_tariffs
            try:
                await self._store.async_save(payload)
                # HA Store logs some disk failures without raising them.
                if verify and await self._store.async_load() != payload:
                    _LOGGER.warning("Charge plan or discharge release obligation was not persisted — retrying")
                    return False
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Failed to persist charge plan to Store", exc_info=True)
                return False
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
        if self._suspend_save:
            return
        task = self.hass.async_create_task(self._async_save_schedule())
        self._schedule_save_tasks.add(task)
        task.add_done_callback(self._schedule_save_tasks.discard)

    def _prepare_tariff_replan(self) -> None:
        """Apply available intervals under the control lock and queue their checkpoint."""
        entry_data = self.config_entry.data
        if (
            not entry_data.get(CONF_REPLAN_TARIFFS) or not self._discharge_storage_ready
            or self._shutdown_requested or self.hass.state in (CoreState.stopping, CoreState.final_write)
            or self._tariffs != _configured_tariffs(entry_data)
        ):
            return
        if self.control_mode != MODE_AUTO:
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
            if self._discharge_save_deferred:
                self._discharge_save_deferred = False
                if saved and running:
                    self._discharge_last_attempt = None
                    self.hass.async_create_task(self.async_request_refresh(), eager_start=False)

    def _tariff_save_in_progress(self) -> bool:
        return self._tariff_save_task is not None and not self._tariff_save_task.done()

    def _defer_discharge_save(self) -> bool:
        """Keep the previous release marker until storage is available for verification."""
        if self._tariff_save_request is not None or self._tariff_save_in_progress():
            self._discharge_save_deferred = True
            return True
        return False

    async def _async_load_schedule(self) -> bool:
        """Restore the plan and finish any tariff change that required a reload."""
        await self._async_restore_schedule()
        replan = bool(self.config_entry.data.get(CONF_REPLAN_TARIFFS))
        self._prepare_tariff_replan()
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
        self._store_load_attempt = self.hass.loop.time()
        try:
            data = await self._store.async_load()
        except Exception:  # noqa: BLE001
            self._store_load_failed = True
            _LOGGER.warning("Failed to load charge plan from Store", exc_info=True)
            return

        self._store_load_failed = False
        self._discharge_storage_ready = True
        release_entity = data.get("discharge_release_entity") if isinstance(data, dict) else None
        if isinstance(release_entity, str) and release_entity.startswith("number."):
            self._discharge_release_entity = release_entity
            self._discharge_release_pending = True
            self._discharge_may_be_applied = True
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
        return get_battery_soc(self.hass, self._battery_soc_entity)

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

    def _get_entity_float(self, entity_id: str | None) -> float | None:
        """Read a numeric entity state, returning None when unavailable or invalid."""
        return get_entity_float(self.hass, entity_id)

    def _read_meter_delta(
        self,
        *,
        entity_id: str | None,
        last_attr: str,
        unit_attr: str,
    ) -> tuple[bool, float | None]:
        """Return a positive meter delta and update the stored baseline."""
        last_kwh = getattr(self, last_attr)
        new_last, delta, unit = read_meter_delta(self.hass, entity_id, last_kwh, last_unit=getattr(self, unit_attr))
        if new_last is not None:
            setattr(self, last_attr, new_last)
            setattr(self, unit_attr, unit)
            return True, delta
        return False, None

    def _update_cost_tracking(self, import_eur: float | None, export_eur: float | None) -> None:
        """Update cumulative grid energy costs, revenue, and kWh import/export."""
        updated_consumption, consumption_delta_kwh = self._read_meter_delta(
            entity_id=self._grid_consumption_entity,
            last_attr="_last_grid_consumption_kwh",
            unit_attr="last_grid_consumption_unit",
        )
        updated_feed_in, feed_in_delta_kwh = self._read_meter_delta(
            entity_id=self._grid_feed_in_energy_entity,
            last_attr="_last_grid_feed_in_kwh",
            unit_attr="last_grid_feed_in_unit",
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

    def _clear_solar_history(self) -> None:
        self._solar_samples.clear()
        self._solar_surplus_mean = None

    def _sample_solar_surplus(self) -> None:
        """Append a solar surplus sample and recompute the 15-min sliding mean.

        Skips silently when the optional entity is not configured, unavailable,
        or has an invalid/non-numeric state. Negative values are treated as zero.
        The deque is trimmed to the last 15 minutes on every call.
        """
        self._solar_surplus_mean = sample_solar_surplus(
            self.hass, self.solar_surplus_entity, self._solar_samples
        )
        if self.solar_surplus_entity:
            self._reserve_power(self.solar_surplus_entity)

    def _update_soc_hysteresis(self, soc: float) -> None:
        """Update SOC hysteresis blocked flags (Schmitt-trigger style)."""
        new_state = decision_update_soc_hysteresis(
            soc,
            max_soc=self.max_soc,
            min_soc=self.min_soc,
            hysteresis=self.soc_hysteresis,
            has_solar_surplus=self._solar_surplus_entity is not None,
            target_soc=self.target_soc if self.target_soc_mode else None,
            state=SocHysteresisState(
                charge_blocked_by_soc=self._charge_blocked_by_soc,
                discharge_blocked_by_soc=self._discharge_blocked_by_soc,
                discharge_solar_only=self._discharge_solar_only,
            ),
        )
        self._charge_blocked_by_soc = new_state.charge_blocked_by_soc
        self._discharge_blocked_by_soc = new_state.discharge_blocked_by_soc
        self._discharge_solar_only = new_state.discharge_solar_only

    def _determine_action(self) -> str:
        """Deterministic priority stack — returns charge/discharge/idle."""
        # The decision engine does not touch the SOC flags unless it had
        # a usable SOC reading. Build the result with the latched state
        # preserved, then apply the new flags back to the coordinator.
        result = decision_determine_action(
            state=DecisionState(
                control_mode=self._decision_mode,
                charge_allowed=self.charge_allowed and not self._grid_charge_paused,
                discharge_allowed=self.discharge_allowed,
                max_soc=self.max_soc,
                min_soc=self.min_soc,
                soc_hysteresis=self.soc_hysteresis,
                charge_hours=self._charge_hours,
                discharge_hours=self._discharge_hours,
                pv_charge_hours=self._pv_charge_hours,
                solar_surplus_entity=self.solar_surplus_entity if self._pv_source_usable else None,
                target_soc=self.target_soc if self.target_soc_mode else None,
            ),
            soc_state=SocHysteresisState(
                charge_blocked_by_soc=self._charge_blocked_by_soc,
                discharge_blocked_by_soc=self._discharge_blocked_by_soc,
                discharge_solar_only=self._discharge_solar_only,
            ),
            hass=self.hass,
            battery_soc_entity=self._battery_soc_entity,
            now=dt_util.now(),
        )
        if result.action == ACTION_IDLE and self._get_battery_soc() is None:
            _LOGGER.debug("Battery SOC unavailable — falling back to idle")
        self._charge_blocked_by_soc = result.soc_state.charge_blocked_by_soc
        self._discharge_blocked_by_soc = result.soc_state.discharge_blocked_by_soc
        self._discharge_solar_only = result.soc_state.discharge_solar_only
        return result.action

    def _resolve_published_action(self, live_action: str) -> str:
        """Apply the action-change debounce to a live decision-engine result."""
        unsafe_charge = (
            self._last_published_action == ACTION_CHARGE and self._grid_charge_paused
        ) or (
            self._last_published_action == ACTION_PV_CHARGE and not self._pv_source_usable
        )
        # Do not continue a grid charge after its authorization ends during debounce.
        reserve_transition = self.target_soc_mode and (
            self.peak_import_limit > 0 or self._idle_reserve_depleted()
        )
        unsafe_charge |= (
            reserve_transition and self._last_published_action in (ACTION_CHARGE, ACTION_PV_CHARGE)
            and live_action != self._last_published_action
        )
        result = decision_resolve_published_action(
            live_action,
            control_mode=self._decision_mode,
            action_confirm_seconds=self.action_confirm_seconds,
            discharge_blocked_by_soc=self._discharge_blocked_by_soc or (
                reserve_transition and self._last_published_action == ACTION_DISCHARGE
                and live_action != ACTION_DISCHARGE
            ),
            charge_blocked_by_soc=self._charge_blocked_by_soc or unsafe_charge,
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

    @property
    def _decision_mode(self) -> str:
        """Stop active decisions during repair or startup grace, retaining the owner's mode."""
        if self.target_soc_mode and (not self._reserve_ready or self._get_battery_soc() is None):
            return MODE_OFF
        return self.control_mode

    @property
    def _pv_source_usable(self) -> bool:
        """A grid meter outage permits only independently measured PV charging."""
        return not self.target_soc_mode or (
            self.solar_surplus_entity is not None and (
                not self._grid_charge_paused or self._reserve_power(self.solar_surplus_entity)[0] == "ready"
            )
        )

    def _target_soc_limits(self, action: str | None) -> tuple[float, float]:
        """Bound all active RAM decisions, including signed idle and feedback corrections."""
        if not self.target_soc_mode or self.control_mode == MODE_OFF or self._shutdown_requested:
            return -math.inf, math.inf
        status = self.target_soc_status
        if status == "invalid_bounds" or self._get_battery_soc() is None:
            return 0.0, 0.0
        paused = self._grid_charge_paused
        if paused and action == ACTION_CHARGE:
            return 0.0, 0.0
        minimum = -math.inf
        if self._discharge_blocked_by_soc or (action == ACTION_PV_CHARGE and paused):
            minimum = 0.0
            if action in (ACTION_CHARGE, ACTION_PV_CHARGE):
                # A trailing average or a feedback correction cannot establish spare PV now.
                _, solar_w = self._reserve_power(self.solar_surplus_entity)
                minimum = -max(0.0, solar_w or 0.0)
        no_idle_recharge = action in (None, ACTION_IDLE) and self._idle_reserve_depleted()
        return minimum, 0.0 if paused or no_idle_recharge else math.inf

    def _reserve_window(self) -> str | None:
        """Reserve interventions run in real Idle and regular Charge windows only."""
        if self._decision_mode == MODE_FORCE_CHARGE:
            return ACTION_CHARGE
        if self._decision_mode not in (MODE_AUTO, MODE_MANUAL):
            return None
        now = dt_util.now()
        if active_slot(self._pv_charge_hours, now):
            return None
        if active_slot(self._charge_hours, now):
            return ACTION_CHARGE
        return None if active_slot(self._discharge_hours, now) else ACTION_IDLE

    def _idle_reserve_depleted(self) -> bool:
        soc = self._get_battery_soc()
        return soc is not None and soc < self.target_soc and self._reserve_window() == ACTION_IDLE

    def _reserve_solar_power(self) -> float | None:
        entity = self.solar_surplus_entity
        if not entity or entity in (self.battery_power_entity, self.grid_consumer_entity):
            return None
        state = self.hass.states.get(entity)
        solar = self._reserve_power(entity)[1]
        if solar is None:
            return None
        battery = self.battery_power_entity
        if (
            battery and battery != self.grid_power_entity and (self._reserve_power(battery)[1] or 0.0) < 0
            and self.hass.states.get(battery).last_reported >= state.last_reported
        ):
            stamp = self.hass.states.get(battery).last_reported
            self._solar_contradicted_at = max(self._solar_contradicted_at or stamp, stamp)
        if (
            self._solar_contradicted_at and state.last_reported <= self._solar_contradicted_at
            and not (
                self._net_demand is not None and self._net_demand < 0 and self._pair_times
                and min(self._pair_times) >= self._solar_contradicted_at
            )
        ):
            return None
        # Meter loss cannot make the same solar acquisition authorize more export.
        if self._verified_site_surplus and state.last_reported <= self._verified_site_surplus[0]:
            verified = self._verified_site_surplus[1]
            if self._net_demand is None and solar > verified:
                return None
            return min(solar, verified)
        return solar

    def _peak_discharge_power(self) -> float:
        if (
            self._peak_min_soc_blocked or not self.discharge_allowed
            or self._desired_discharge_entity() or self._discharge_may_be_applied
        ):
            return 0.0
        limit = self.discharge_power
        if self.max_discharge_power_entity:
            device = self._get_entity_float(self.max_discharge_power_entity)
            if device is None or not math.isfinite(device) or device < -1:
                return 0.0
            if device != -1:
                limit = min(limit, device)
        return max(0.0, limit)

    def _reserve_power(self, entity: str | None) -> tuple[str, float | None]:
        """Accept fresh power reports in acquisition order for each reserve source."""
        if not entity:
            return "missing", None
        return self._record_reserve_power(entity, self.hass.states.get(entity))

    def _record_reserve_power(self, entity: str, state: Any) -> tuple[str, float | None]:
        status, watts = self._fresh_power(state)
        previous = self._reserve_report_times.get(entity)
        if entity == self.battery_power_entity and self._steady_battery and (
            watts != self._steady_battery[0] or previous is not None and state.last_reported < previous
        ):
            self._steady_battery = None
        invalid = self._reserve_invalid_times.get(entity)
        independent_solar = entity == self.solar_surplus_entity and entity not in (
            self.grid_power_entity, self.battery_power_entity, self.grid_consumer_entity
        )
        if watts is None:
            if entity in (self.grid_power_entity, self.battery_power_entity):
                self._pair_demand = None
                self._held_exact_demand = None
            if entity == self.grid_power_entity and self._ramp_grid:
                # A pre-outage grid sample cannot be recovered by a later battery bracket.
                self._ramp_grid = (self._ram_changed_at, self._ramp_grid[1], None)
            if status != "stale" and (previous is not None or state is not None):
                now = dt_util.utcnow()
                stamp = getattr(state, "last_reported", None)
                if not isinstance(stamp, datetime) or not stamp.tzinfo or stamp > now:
                    stamp = invalid or now
                cutoff = max(invalid or previous or stamp, stamp)
                self._reserve_invalid_times[entity] = cutoff
                if independent_solar and self._solar_report and cutoff >= self._solar_report[0]:
                    self._solar_report = cutoff, 0.0
                    self._solar_revised_at = cutoff
            return status, None
        if invalid is not None and (
            state.last_reported < invalid or previous is not None and state.last_reported == invalid
        ):
            return "out_of_order", None
        if entity == self.grid_power_entity:
            report = self._peak_reports.get(entity)
            if report and report[0] and state.last_reported < report[0]:
                return "out_of_order", None
        if previous is not None and state.last_reported < previous:
            return "out_of_order", None
        if (
            self._verified_site_surplus and self._verified_site_surplus[1] > 0
            and self._pair_times and self._pair_watts
        ):
            # A disputed acquisition cannot justify export, even if its partner has since dropped out.
            grid_at, battery_at = self._pair_times
            grid_w, battery_w = self._pair_watts
            if (
                entity == self.grid_power_entity and state.last_reported == grid_at and watts > grid_w
                or entity == self.battery_power_entity and state.last_reported == battery_at and watts < battery_w
            ):
                self._verified_site_surplus = self._verified_site_surplus[0], 0.0
                self._pair_demand = None
        if independent_solar:
            if self._solar_report and state.last_reported <= self._solar_report[0]:
                last_at, last_watts = self._solar_report
                if state.last_reported < last_at:
                    return "out_of_order", None
                if watts < last_watts:
                    self._solar_revised_at = last_at
                watts = min(watts, last_watts)
            self._solar_report = state.last_reported, watts
        self._reserve_invalid_times.pop(entity, None)
        self._reserve_report_times[entity] = state.last_reported
        if entity == self.battery_power_entity and state.last_reported != previous:
            before = self._steady_battery[2] if self._steady_battery else state.last_reported
            self._steady_battery = watts, before, state.last_reported
        return "ready", watts

    def _limited_battery_brackets_grid(self, grid_at: datetime, grid_w: float) -> bool:
        """At Min SOC or the discharge limit, the grid can stay above its command."""
        if self._steady_battery is None or self._ram_changed_at is None:
            return False
        watts, before, after = self._steady_battery
        if not (
            self._ram_changed_at < before < grid_at < after
            and (after - before).total_seconds() <= self.pair_window_seconds
        ):
            return False
        soc = self._get_battery_soc()
        return self._reserve_window() == ACTION_IDLE and soc is not None and (
            watts == 0 and soc <= self.min_soc
            or watts < 0 and watts == -self._peak_discharge_power()
            and self._last_applied_setpoint is not None
            and grid_w > self._last_applied_setpoint + 2 * GRID_TARGET_TOLERANCE_W
        )

    def _can_shave_demand_range(self, minimum: float, maximum: float) -> bool:
        """The target must avoid charging at the low end and excessive discharge at the high end."""
        return (
            self._peak_allowance is not None and self._reserve_window() is not None
            and max(self._peak_allowance, maximum - self._peak_discharge_power()) <= minimum
        )

    def _paired_site_demand(self) -> tuple[str | None, float | None]:
        """Infer net site demand from simultaneous signed grid and battery powers."""
        grid = self.grid_power_entity
        battery = self.battery_power_entity
        grid_status, grid_w = self._reserve_power(grid)
        if grid_w is None:
            return "grid_invalid" if grid_status == "out_of_order" else f"grid_{grid_status}", None
        if battery and battery in (grid, self.solar_surplus_entity, self.grid_consumer_entity):
            return "shared_source", None
        battery_status, battery_w = self._reserve_power(battery)
        if battery_w is None:
            return "unpaired_reports" if battery_status == "out_of_order" else f"battery_{battery_status}", None
        grid_at = self.hass.states.get(grid).last_reported
        battery_at = self.hass.states.get(battery).last_reported
        within_hold_skew = abs(grid_at - battery_at) <= PAIR_HOLD
        now = dt_util.utcnow()
        target = self._last_applied_setpoint
        latest_grid_w = grid_w
        noisy_plateau = False
        limited_battery = False
        if self._ramp_grid and grid_at > self._ramp_grid[0]:
            # A staggered pair during an ESS ramp mixes two different battery flows.
            prior_at, prior_w, earlier_w = self._ramp_grid
            recent = (
                self._ram_changed_at < prior_at and (grid_at - prior_at).total_seconds() <= self.pair_window_seconds
            )
            # Recognize oscillation around the command or a reversal close to
            # it. Two readings approaching from the same side can still ramp.
            noisy_plateau = (
                recent and target is not None
                and prior_at <= battery_at <= grid_at
                and max(abs(prior_w - target), abs(grid_w - target)) <= GRID_TARGET_TOLERANCE_W
                and (
                    min(grid_w, prior_w) <= target <= max(grid_w, prior_w)
                    or earlier_w is not None and abs(earlier_w - target) <= GRID_TARGET_TOLERANCE_W
                    and (earlier_w < prior_w > grid_w or earlier_w > prior_w < grid_w)
                )
            )
            settled = (
                self._ram_changed_at < prior_at <= min(grid_at, battery_at) and abs(grid_w - prior_w) <= 1
            )
            self._ramp_grid = None if settled else (grid_at, grid_w, prior_w if recent else None)
            # Equal battery reports can be silent in HA. By the next refresh a
            # newer grid sample can already have replaced the bracketed one.
            if (
                self._ramp_grid and recent and battery_at < grid_at and min(grid_w, prior_w) > 0
                and now - prior_at <= METER_MAX_AGE
                and abs(grid_w - prior_w) <= 2 * GRID_TARGET_TOLERANCE_W
                and self._limited_battery_brackets_grid(prior_at, min(grid_w, prior_w))
            ):
                limited_battery = True
                grid_at, grid_w = prior_at, prior_w
        if self._ramp_grid and not limited_battery and grid_w > 0 and grid_at < battery_at:
            limited_battery = self._limited_battery_brackets_grid(grid_at, grid_w)
        times = (grid_at, battery_at)
        skew = abs(grid_at - battery_at)
        fresh_pair = self._pair_times is None or all(
            new > old for new, old in zip(times, self._pair_times, strict=True)
        )
        # A noisy grid bracket only bounds demand. Use its high end for the
        # discharge floor and its low end to prevent charging from the grid.
        demand = grid_w - battery_w
        minimum_demand = None
        if limited_battery and battery_w < 0:
            demand = max(grid_w, latest_grid_w) + GRID_TARGET_TOLERANCE_W - battery_w
            minimum_demand = min(grid_w, latest_grid_w) - GRID_TARGET_TOLERANCE_W - battery_w
        elif self._ramp_grid is not None and noisy_plateau and grid_at != battery_at and not limited_battery:
            demand = target + GRID_TARGET_TOLERANCE_W - battery_w
            minimum_demand = target - GRID_TARGET_TOLERANCE_W - battery_w
        if self._held_exact_demand:
            held, expires = self._held_exact_demand
            if not within_hold_skew or now >= expires or (
                fresh_pair and minimum_demand is not None and not minimum_demand <= held <= demand
            ):
                self._held_exact_demand = None
        unresolved = grid_at != battery_at and (
            self._ramp_grid is not None and not (noisy_plateau or limited_battery)
            or self._ram_changed_at is not None and min(times) <= self._ram_changed_at < max(times)
            or minimum_demand is not None and not self._can_shave_demand_range(minimum_demand, demand)
        )
        if not fresh_pair or skew.total_seconds() > self.pair_window_seconds or unresolved:
            if self._pair_demand is None or not self._pair_times:
                return "unpaired_reports", None
            if self._pair_demand < 0:
                battery_export = battery_at > self._pair_times[1] and battery_w < 0
                grid_reversal = (
                    grid_at > self._pair_times[0] and grid_w > 0
                    and self._last_applied_setpoint is not None and self._last_applied_setpoint < 0
                )
                if battery_export or grid_reversal:
                    self._solar_contradicted_at = max(self._solar_contradicted_at or grid_at, *times)
                    return "unpaired_reports", None
            if times == self._pair_times:
                return None, self._pair_demand
            if self._pair_wait_since is None:
                self._pair_wait_since = now
            if (
                now - self._pair_wait_since < PAIR_HOLD and skew <= PAIR_HOLD
                and now - min(self._pair_times) <= METER_MAX_AGE
            ):
                return None, self._pair_demand
            return "unpaired_reports", None
        if not math.isfinite(demand):
            return "unpaired_reports", None
        at, surplus = max(times), max(0.0, -demand)
        if self._verified_site_surplus:
            last_at, last_surplus = self._verified_site_surplus
            # A source replacement can present an older snapshot or a conflicting duplicate.
            if at < last_at or at == last_at and surplus > last_surplus:
                return "unpaired_reports", None
        self._verified_site_surplus = at, surplus
        # A range may authorize shaving under today's limits while the previous
        # exact demand still protects a policy change during its original hold.
        if minimum_demand is None:
            self._held_exact_demand = None
        elif (
            within_hold_skew and self._pair_min_demand is None and self._pair_times is not None
            and self._pair_demand is not None and minimum_demand <= self._pair_demand <= demand
        ):
            expires = min((self._pair_wait_since or now) + PAIR_HOLD, min(self._pair_times) + METER_MAX_AGE)
            self._held_exact_demand = self._pair_demand, expires
        self._pair_times, self._pair_demand = times, demand
        self._pair_min_demand = minimum_demand
        self._pair_watts = grid_w, battery_w
        self._pair_wait_since = None
        return None, demand

    def _update_peak_state(self) -> None:
        self._peak_control_status = "disabled"
        self._peak_control_reason = None
        self._peak_allowance = None
        self._net_demand = None
        self._net_min_demand = None
        self._observe_peak_meters()
        if not self.target_soc_mode or self._decision_mode == MODE_OFF:
            self._recover_grid_after = None
            return
        if self.peak_import_limit > 0:
            self._peak_allowance = self._peak_budget.allowance(dt_util.now(), self.peak_import_limit)
        reason, self._net_demand = self._paired_site_demand()
        # Every demand in the bracket must allow the requested peak discharge
        # without grid charging, including when SOC or discharge limits change.
        if self._net_demand is not None and self._pair_min_demand is not None:
            if self._can_shave_demand_range(self._pair_min_demand, self._net_demand):
                self._net_min_demand = self._pair_min_demand
            elif self._held_exact_demand and dt_util.utcnow() < self._held_exact_demand[1]:
                self._net_demand = self._held_exact_demand[0]
            else:
                reason, self._net_demand = "unpaired_reports", None
        solar = self.solar_surplus_entity
        if (
            self._net_demand is not None and self._net_demand < 0 and self._pair_times
            and self._reserve_window() == ACTION_IDLE
            and solar and solar not in (self.battery_power_entity, self.grid_consumer_entity)
        ):
            _, watts = self._reserve_power(solar)
            solar_at = self._reserve_invalid_times.get(solar) or self._reserve_report_times.get(solar)
            paired_at = max(self._pair_times)
            if solar_at and (
                solar_at > paired_at or solar_at == paired_at == self._solar_revised_at
            ) and (watts or 0) < -self._net_demand:
                # Falling PV precedes the next grid/battery pair. Exporting its old
                # surplus could now draw the difference from the battery.
                reason, self._net_demand = "unpaired_reports", None
        if reason:
            self._pair_demand = None
            self._pair_wait_since = None
            self._held_exact_demand = None
        if self.peak_import_limit <= 0:
            self._recover_grid_after = None
            return
        if self.target_soc_status != "ready":
            meter = self._peak_reports.get(self.grid_consumption_entity)
            if meter is not None and meter[0] is not None and meter[1] is not None:
                self._recover_grid_after = meter[0]
        elif self._recover_grid_after and self.hass.states.get(self.grid_power_entity).last_reported < self._recover_grid_after:
            reason = "grid_delayed"
        elif self._peak_allowance is None:
            reason = "allowance_unavailable"
        else:
            self._recover_grid_after = None
        self._peak_control_reason = reason
        self._peak_control_status = "monitoring_only" if reason else "available"

    def _ram_bounds(self, *, configured: bool = True) -> tuple[float, float]:
        """Return the device range, optionally intersected with configured grid limits."""
        state = self.hass.states.get(self.ac_grid_setpoint_entity)
        attrs = state.attributes if state else {}
        minimum, maximum = attrs.get("min"), attrs.get("max")
        low = self.min_grid_setpoint if configured else -math.inf
        high = self.max_grid_setpoint if configured else math.inf
        if isinstance(minimum, (float, int)) and math.isfinite(minimum):
            low = max(low, minimum)
        if isinstance(maximum, (float, int)) and math.isfinite(maximum):
            high = min(high, maximum)
        return low, high

    def _reserve_decision(
        self, action: str, target: float, live_action: str, is_reduced: bool,
        calculation: dict[str, float] | None,
    ) -> tuple[str, float]:
        """Choose an absolute grid target. Battery watts equal grid watts minus net demand."""
        window = self._reserve_window()
        if window is None or action not in (ACTION_IDLE, ACTION_CHARGE):
            return action, target
        demand = self._net_demand
        solar = self._reserve_solar_power()
        refill = (
            self._idle_reserve_depleted() and action == live_action == ACTION_IDLE
            and not self._charge_blocked_by_soc and (solar or 0) > 0 and self.charge_power > 0
            and (demand is None or demand < 0)
        )
        active_peak = self._peak_control_status == "available"
        if not refill and not active_peak:
            return action, target

        minimum, maximum = self._ram_bounds()
        if is_reduced:
            minimum = max(minimum, -self.reduced_max_grid_feed_in)
        if refill:
            # Only the independently measured surplus can authorize intentional refill.
            if demand is None:
                demand = -solar
            charge = min(solar, -demand, self.charge_power)
            raw = demand + charge
            intervention = "solar_refill"
            action = ACTION_PV_CHARGE
            safe_min, safe_max = demand, min(0.0, raw)
        else:
            assert demand is not None and self._peak_allowance is not None
            charging = action == live_action == ACTION_CHARGE and window == ACTION_CHARGE
            charge = min(self.charge_power, max(0.0, target - demand)) if charging else 0.0
            safe_min = demand
            if demand > self._peak_allowance:
                safe_min -= self._peak_discharge_power()
            safe_max = demand + charge
            if self._net_min_demand is not None:
                safe_max = min(safe_max, self._net_min_demand)
            # In Idle an export surplus may stay on site under ordinary ESS control.
            if (
                not charging and demand < 0 and not self._charge_blocked_by_soc
                and not self._idle_reserve_depleted()
            ):
                safe_max = max(demand, min(0.0, target))
            raw = max(safe_min, min(safe_max, self._peak_allowance))
            if self._pair_wait_since is not None and self._applied_reserve and self._last_applied_setpoint is not None:
                raw = max(safe_min, min(safe_max, self._last_applied_setpoint))

        bounded = max(minimum, min(maximum, raw))
        if minimum > maximum or not safe_min <= bounded <= safe_max:
            self._peak_control_status = "limited"
            self._peak_control_reason = "setpoint_bounds"
            intervention = "none"
            action = ACTION_DISCHARGE if bounded < demand else ACTION_IDLE
        elif not refill:
            if bounded < demand:
                action, intervention = ACTION_DISCHARGE, "peak_discharge"
            elif charging:
                action = ACTION_CHARGE if bounded > demand else ACTION_IDLE
                intervention = "peak_trim" if bounded < safe_max and self._peak_allowance < safe_max else "none"
            else:
                action, intervention = ACTION_IDLE, "none"

        self._reserve_intervention = intervention
        self._reserve_grid_target = bounded
        if calculation is not None:
            if refill:
                calculation.update(
                    setting_w=0.0, pv_charge_w=charge, surplus_w=demand,
                    grid_consumer_w=0.0, battery_feedback_w=0.0, limits_w=bounded - raw,
                )
            else:
                calculation["limits_w"] += bounded - target
        return action, bounded

    def _compute_setpoint(
        self, action: str, *, is_reduced: bool = False,
        calculation: dict[str, float] | None = None,
    ) -> float:
        """Compute the clamped grid setpoint for the given action."""
        minimum, maximum = self._target_soc_limits(action)
        target = decision_compute_setpoint(
            action,
            is_reduced=is_reduced,
            charge_power=self.charge_power,
            discharge_power=self.discharge_power,
            idle_setpoint=self.idle_setpoint,
            min_grid_setpoint=max(minimum, self.min_grid_setpoint),
            max_grid_setpoint=min(maximum, self.max_grid_setpoint),
            charge_blocked_by_soc=self._charge_blocked_by_soc,
            discharge_solar_only=self._discharge_solar_only,
            solar_surplus_mean=self._solar_surplus_mean,
            pv_charge_share=self.pv_charge_share,
            reduced_max_grid_feed_in=self.reduced_max_grid_feed_in,
            grid_consumer_offset=(
                self._grid_consumer_offset if self.control_mode != MODE_OFF else 0.0
            ),
            battery_feedback=self._battery_feedback,
            calculation=calculation,
        )
        if self._battery_feedback is not None:
            self._battery_target = target
        return target

    # ------------------------------------------------------------------
    # Setpoint application
    # ------------------------------------------------------------------

    async def _apply_setpoint(
        self, target_setpoint: float, action: str | None = None, *, force: bool = False,
    ) -> bool:
        """Write RAM, recording success independently of skipped/failed writes."""
        generation = self._grid_consumer_generation
        clearing = self._grid_consumer_clear_pending
        battery_generation = self._battery_generation
        battery_entity = self._ac_grid_setpoint_entity
        battery_clearing = self._battery_clear_pending
        battery_write = (
            self.battery_power_control_enabled and self._battery_feedback_status in ("waiting", "active")
            and (self._battery_action == action or (
                self._reserve_grid_target is not None and self._battery_action == ACTION_CHARGE
            ))
        )
        minimum, maximum = self._target_soc_limits(action)
        if self._reserve_grid_target is not None:
            minimum = maximum = self._reserve_grid_target
        target_setpoint = max(minimum, min(target_setpoint, maximum))
        reserve = self._reserve_grid_target is not None and self.control_mode != MODE_OFF
        low, high = self._ram_bounds(configured=reserve and not self._shutdown_requested)
        if not low <= target_setpoint <= high:
            return False
        if action == ACTION_DISCHARGE and self._discharge_solar_only:
            minimum = max(minimum, target_setpoint)
        previous = self._last_applied_setpoint
        if self.grid_power_entity and previous is None:
            previous = self._get_entity_float(self.ac_grid_setpoint_entity)
        intervention = self._reserve_intervention if self.control_mode != MODE_OFF else "none"
        applied = await actuation_apply_setpoint(
            self.hass,
            entity_id=self._ac_grid_setpoint_entity,
            target_setpoint=target_setpoint,
            action=action,
            last_applied_setpoint=self._last_applied_setpoint,
            setpoint_deadband=self.setpoint_deadband,
            safe_range=(minimum, maximum),
            force=(
                force or clearing or battery_clearing or self._applied_reserve != reserve
                or self._applied_intervention != intervention
                or battery_write and target_setpoint != self._battery_baseline
            ),
            allow_unknown=True,
        )
        if applied:
            if battery_entity != self._ac_grid_setpoint_entity:
                return False
            self._applied_intervention = intervention
            self._applied_reserve = reserve
            self._applied_action = action or ACTION_IDLE
            if self.grid_power_entity and target_setpoint != previous:
                self._ram_changed_at = dt_util.utcnow()
                _, measured = self._reserve_power(self.grid_power_entity)
                self._ramp_grid = (
                    (self._ram_changed_at, measured, None)
                    if measured is not None and (abs(measured - target_setpoint) > 1 or self._pair_min_demand is not None)
                    else None
                )
            if battery_generation == self._battery_generation:
                if battery_write:
                    if target_setpoint != self._battery_baseline:
                        self._battery_report_after = dt_util.utcnow() + timedelta(seconds=RAM_REFRESH_SECONDS)
                    self._battery_baseline = target_setpoint
                if battery_clearing:
                    self._battery_clear_pending = False
            self._last_applied_setpoint = target_setpoint
            self._last_ram_write = self.hass.loop.time()
            self._ram_refresh_due = False
            if clearing and generation == self._grid_consumer_generation:
                self._grid_consumer_clear_pending = False
        return applied

    async def _ensure_idle_fallback(self) -> bool:
        """Establish the permanent fallback before issuing any active RAM target."""
        state = self.hass.states.get(self._grid_setpoint_entity)
        if state is None or state.state in ("unknown", "unavailable"):
            return False
        try:
            current = float(state.state)
        except (ValueError, TypeError):
            return False
        if not math.isfinite(current):
            return False
        if current == self.idle_setpoint:
            self._permanent_waiting_readback = False
            return True
        # MQTT readback may lag service completion. Do not turn RAM echoes
        # into repeated flash writes while waiting for the permanent value.
        if (
            self._permanent_waiting_readback
            and self._last_applied_permanent == self.idle_setpoint
            and self._last_permanent_write is not None
            and self.hass.loop.time() - self._last_permanent_write < UPDATE_INTERVAL_SECONDS
        ):
            return True
        target = self.idle_setpoint
        applied = await actuation_apply_setpoint(
            self.hass,
            entity_id=self._grid_setpoint_entity,
            target_setpoint=target,
            action=ACTION_IDLE,
            last_applied_setpoint=self._last_applied_permanent,
            setpoint_deadband=0,
            force=True,
        )
        if applied:
            self._last_applied_permanent = target
            self._last_permanent_write = self.hass.loop.time()
            self._permanent_waiting_readback = True
        return applied and self.idle_setpoint == target

    def _desired_discharge_entity(self) -> str | None:
        """Regular Charge windows are independent of charge eligibility/debounce."""
        entity = self._max_discharge_power_entity
        if (
            self._shutdown_requested or self.hass.state in (CoreState.stopping, CoreState.final_write)
            or not self.disable_discharge or not entity
        ):
            return None
        if self.control_mode == MODE_FORCE_CHARGE:
            return entity
        now = dt_util.now()
        if (
            self.control_mode in (MODE_AUTO, MODE_MANUAL)
            and active_slot(self._charge_hours, now)
            and not active_slot(self._pv_charge_hours, now)
        ):
            return entity
        return None

    async def _async_reconcile_discharge(self, *, shutdown: bool = False) -> None:
        """Persist before holding; finish previous cleanup before a new hold."""
        if self._store_load_failed:
            if shutdown or self.hass.loop.time() - self._store_load_attempt >= RAM_REFRESH_SECONDS:
                await self._async_load_schedule()
        if not self._discharge_storage_ready:
            return
        # At most release old, hold new, then correct an in-flight change.
        for _ in range(3):
            desired = self._desired_discharge_entity()
            entity = self._discharge_release_entity
            if entity and (self._discharge_release_pending or entity != desired):
                self._discharge_release_pending = True
                value = -1
            elif desired:
                entity, value = desired, 0
            else:
                return
            previous = self._discharge_last_attempt
            if (
                not shutdown and previous is not None
                and previous[:2] == (entity, value)
                and self.hass.loop.time() - previous[2] < RAM_REFRESH_SECONDS
            ):
                return
            self._discharge_last_attempt = (entity, value, self.hass.loop.time())
            if value == 0 and not self._discharge_may_be_applied:
                if not discharge_limit_available(self.hass, entity):
                    if self._discharge_release_entity:
                        self._discharge_release_pending = True
                        continue
                    return
                if self._defer_discharge_save():
                    return
                self._discharge_release_entity = entity
                if not await self._async_save_schedule(verify=True):
                    self._discharge_last_attempt = (entity, value, self.hass.loop.time())
                    return
                # Mode, schedule, toggle or configuration may change during disk I/O.
                if self._desired_discharge_entity() != entity:
                    continue
            # A staged marker alone does not authorize changing an untouched limit.
            write_needed = value == 0 or self._discharge_may_be_applied
            if write_needed and not discharge_limit_available(self.hass, entity):
                if value == 0 and not self._discharge_may_be_applied:
                    self._discharge_release_pending = True
                    continue
                return
            if value == 0:
                self._discharge_may_be_applied = True
            applied = not write_needed or await apply_discharge_limit(self.hass, entity, value)
            self._discharge_last_attempt = (entity, value, self.hass.loop.time())
            if not applied:
                if value == 0 and self._desired_discharge_entity() != entity:
                    continue
                return
            if value == -1:
                if shutdown or self.hass.state is CoreState.stopping or self._defer_discharge_save():
                    self._discharge_may_be_applied = False
                    return
                if not await self._async_clear_discharge_obligation():
                    return
            elif self._desired_discharge_entity() == entity:
                return
        if not self._shutdown_requested:
            self._debounced_refresh.async_schedule_call()

    async def _async_clear_discharge_obligation(self, _event: Any = None) -> bool:
        """Verify that the released device is no longer recorded for startup cleanup."""
        entity = self._discharge_release_entity
        self._discharge_release_entity = None
        if not await self._async_save_schedule(verify=True):
            self._discharge_release_entity = entity
            return False
        self._discharge_release_pending = False
        self._discharge_may_be_applied = False
        self._discharge_last_attempt = None
        return True

    @callback
    def _schedule_ram_refresh(self, needed: bool) -> None:
        """One timer requests a fresh serialized decision, never a cached write."""
        ram_needed = needed
        discharge_needed = bool(
            self._discharge_release_entity or self._desired_discharge_entity()
            or self._store_load_failed
        )
        # A repeated meter report may update only last_reported, with no state-change event.
        meter_needed = self.target_soc_mode and self.control_mode != MODE_OFF
        needed = not self._shutdown_requested and (needed or discharge_needed or meter_needed)
        if self._ram_timer is not None:
            if needed:
                return
            self._ram_timer()
            self._ram_timer = None
        if not needed or self._shutdown_requested:
            return

        @callback
        def _refresh(_now: datetime) -> None:
            self._ram_timer = None
            if self._shutdown_requested:
                return
            self._ram_refresh_due = self._last_ram_write is None or (
                self.hass.loop.time() - self._last_ram_write >= RAM_REFRESH_SECONDS
            )
            # Let other callbacks at this deadline accept batched consumer input.
            self.hass.async_create_task(self.async_request_refresh(), eager_start=False)

        delay = RAM_REFRESH_SECONDS
        if ram_needed and self._last_ram_write is not None:
            remaining = self._last_ram_write + RAM_REFRESH_SECONDS - self.hass.loop.time()
            if remaining > 0:
                delay = min(delay, remaining)
        if discharge_needed and self._discharge_last_attempt is not None:
            remaining = self._discharge_last_attempt[2] + RAM_REFRESH_SECONDS - self.hass.loop.time()
            delay = min(delay, max(0, remaining))
        self._ram_timer = async_call_later(self.hass, delay, _refresh)

    # ------------------------------------------------------------------
    # Grid feed-in control
    # ------------------------------------------------------------------

    def _is_reduced_feed_in_mode(self, current_price: float | None) -> bool:
        """Return whether the reduced grid feed-in mode should be active."""
        return actuation_is_reduced_feed_in_mode(
            grid_feed_in_control_enabled=self.grid_feed_in_control_enabled,
            current_price=current_price,
            grid_feed_in_price_threshold=self.grid_feed_in_price_threshold,
        )

    async def _apply_grid_feed_in(self, current_price: float | None) -> tuple[bool, float | None]:
        """Control max grid feed-in based on spot price.

        Returns (is_reduced, applied_value).
        """
        is_reduced, applied_value, new_last = await actuation_apply_grid_feed_in(
            self.hass,
            entity_id=self._max_grid_feed_in_entity,
            grid_feed_in_control_enabled=self.grid_feed_in_control_enabled,
            current_price=current_price,
            default_max_grid_feed_in=self.default_max_grid_feed_in,
            reduced_max_grid_feed_in=self.reduced_max_grid_feed_in,
            grid_feed_in_price_threshold=self.grid_feed_in_price_threshold,
            last_applied_feed_in=self._last_applied_feed_in,
        )
        self._last_applied_feed_in = new_last
        return is_reduced, applied_value

    async def _apply_dc_coupled_feed_in(self, is_reduced: bool) -> None:
        """Drive the linked external DC-coupled PV feed-in switch.

        The ``is_reduced`` flag is the same predicate used by
        ``_apply_grid_feed_in`` so the two actuators never disagree.
        See ``actuation.apply_dc_coupled_feed_in`` for the inert-conditions
        and dedup behavior.
        """
        self._last_applied_dc_feed_in_state = (
            await actuation_apply_dc_coupled_feed_in(
                self.hass,
                entity_id=self._dc_coupled_pv_feed_in_entity,
                control_dc_coupled_feed_in=self.control_dc_coupled_feed_in,
                grid_feed_in_control_enabled=self.grid_feed_in_control_enabled,
                control_mode=self.control_mode,
                is_reduced=is_reduced,
                last_applied_state=self._last_applied_dc_feed_in_state,
            )
        )

    # ------------------------------------------------------------------
    # Safety watchdog
    # ------------------------------------------------------------------

    def _get_unsafe_entities(self) -> dict[str, str]:
        """Check critical entities and return the reasons for shutdown."""
        unsafe = get_unsafe_entities(
            self.hass, [self._battery_soc_entity, self._grid_setpoint_entity],
        )
        if self._battery_soc_entity not in unsafe and self._get_battery_soc() is None:
            unsafe[self._battery_soc_entity] = "invalid SOC (expected 0–100%)"
        # victron_gx uses unknown for an inactive/null RAM value; availability
        # is tracked separately and unavailable still means a lost connection.
        ram_state = self.hass.states.get(self._ac_grid_setpoint_entity)
        if ram_state is None or ram_state.state == "unavailable":
            unsafe[self._ac_grid_setpoint_entity] = (
                "missing" if ram_state is None else "unavailable"
            )
        return unsafe

    # ------------------------------------------------------------------
    # Core update method
    # ------------------------------------------------------------------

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
        """Run the decision engine and apply the setpoint.

        The tick is broken into named pipeline methods to keep each
        concern testable in isolation:

        1. ``_sample_solar_surplus`` — refresh the 15-minute solar mean
        2. ``_step_safety`` — watchdog + startup grace + OFF switch
        3. ``_step_decide`` — current price → live action → published
           action (debounced) → computed setpoint
        4. ``_step_apply_setpoint`` — write the setpoint to the ESS
        5. ``_step_load_epex_view`` — read EPEX state, build the
           today/tomorrow price list, normalize the current price
        6. ``_clean_expired_slots`` — drop past schedule slots
        7. ``_apply_grid_feed_in`` — push reduced/default feed-in to ESS
        8. ``_update_cost_tracking`` — accumulate cost/revenue/import/export
        9. ``_build_snapshot`` — assemble the ChargeControlData result
        """
        if self._shutdown_requested:
            return self.data
        self._prepare_tariff_replan()
        self._sample_solar_surplus()
        decision = await self._async_reconcile_setpoint()
        if decision is None:
            return self.data
        current_price_ct, is_reduced, action, setpoint, calculation = decision
        inputs = self._setpoint_inputs()
        price_tariffs = self._tariffs
        price_view = self._step_load_epex_view()
        self._clean_expired_slots()
        try:
            feed_in_active, applied_feed_in = await self._apply_grid_feed_in(
                current_price_ct
            )
        finally:
            # Ancillary service failures must not strand a newly unsafe RAM target.
            if not self._shutdown_requested and inputs != self._setpoint_inputs():
                decision = await self._async_reconcile_setpoint()
                if decision is not None:
                    current_price_ct, is_reduced, action, setpoint, calculation = decision
        if self._shutdown_requested:
            return self.data
        inputs = self._setpoint_inputs()
        try:
            await self._apply_dc_coupled_feed_in(is_reduced=is_reduced)
        finally:
            if not self._shutdown_requested and inputs != self._setpoint_inputs():
                decision = await self._async_reconcile_setpoint()
                if decision is not None:
                    current_price_ct, is_reduced, action, setpoint, calculation = decision
        if self._shutdown_requested:
            return self.data
        # A pricing form may have scheduled a reload while a device write was pending.
        # Let the new coordinator account for that meter delta with its saved tariffs.
        if self._control_ready and price_tariffs == _configured_tariffs(self.config_entry.data):
            self._update_cost_tracking(price_view.eur_per_kwh, price_view.export_eur_per_kwh)
        return self._build_snapshot(
            action=action,
            setpoint=setpoint,
            price_view=price_view,
            feed_in_active=feed_in_active,
            applied_feed_in=applied_feed_in,
            calculation=calculation,
        )

    def _setpoint_inputs(self) -> tuple[Any, ...]:
        """Inputs whose changes require rechecking an in-flight RAM decision."""
        return (
            self.control_mode, self._get_battery_soc(), self.idle_setpoint,
            self._get_unsafe_entities(), self._grid_consumer_generation,
            self.target_soc_status,
            (self.target_soc, self.peak_import_limit, self._reserve_window(),
             self.grid_power_entity, self.solar_surplus_entity, self.grid_consumer_entity,
             self._reserve_power(self.grid_power_entity), self._live_power(self.solar_surplus_entity),
             self._reserve_power(self.battery_power_entity), self._reserve_report_times.copy(),
             self._reserve_solar_power(), self._ram_bounds(),
             self._peak_discharge_power(),
             self._peak_reports.copy() if self.peak_import_limit > 0 else None)
            if self.target_soc_mode else None,
            self._desired_discharge_entity(), self._battery_generation,
            self.battery_power if self.battery_power_control_enabled else None,
            (
                self.charge_power, self.discharge_power, self.charge_allowed, self.discharge_allowed,
                self.min_grid_setpoint, self.max_grid_setpoint, self.min_soc, self.max_soc,
                self.soc_hysteresis, self.reduced_max_grid_feed_in,
                self.grid_feed_in_control_enabled, self.grid_feed_in_price_threshold,
                tuple(self._charge_hours), tuple(self._discharge_hours), tuple(self._pv_charge_hours),
            ) if self.battery_power_control_enabled or self.target_soc_mode else None,
        )

    async def _async_reconcile_setpoint(
        self,
    ) -> tuple[float | None, bool, str, float | None, dict[str, float]] | None:
        """Correct a changed decision before yielding to ancillary services."""
        for _ in range(2):
            await self._step_safety()
            if self._shutdown_requested:
                return None
            await self._async_reconcile_discharge()
            await self._step_safety()
            await self._async_reconcile_discharge()
            if self._shutdown_requested:
                return None
            calculation: dict[str, float] = {}
            current_price_ct, is_reduced, action, setpoint = self._step_decide(
                calculation=calculation
            )
            inputs = self._setpoint_inputs()
            action, setpoint = await self._step_apply_setpoint(action, setpoint, calculation)
            if self._shutdown_requested:
                return None
            if inputs == self._setpoint_inputs():
                break
        else:
            # A request made during a slow write may have exhausted its debounce timer.
            self._debounced_refresh.async_schedule_call()
        return current_price_ct, is_reduced, action, setpoint, calculation

    async def _step_safety(self) -> None:
        """Run the safety watchdog for this tick."""
        now = dt_util.now()
        in_startup_grace = is_in_startup_grace(now, self._safety_startup_deadline)
        unsafe_entities = self._get_unsafe_entities()
        safe = not unsafe_entities
        if safe and self._safety_startup_deadline is not None:
            # First tick with all critical entities reporting a real state
            # ends the grace period early — the watchdog becomes fully
            # active for the rest of the run.
            self._safety_startup_deadline = None
            _LOGGER.debug(
                "Safety watchdog startup grace period cleared after first safe tick"
            )
        if (
            self.control_mode != MODE_OFF
            and not safe
            and not in_startup_grace
        ):
            previous_mode = self.control_mode
            entity_details = ", ".join(
                f"{entity_id} ({reason})"
                for entity_id, reason in unsafe_entities.items()
            )
            _LOGGER.warning(
                "Safety watchdog: %s — switching from %s to OFF",
                entity_details,
                previous_mode,
            )
            self.control_mode = MODE_OFF
            self._safety_startup_deadline = None
            await self.hass.services.async_call(
                "persistent_notification",
                "create",
                {
                    "title": "Victron Charge Control — Safety Stop",
                    "message": (
                        f"System switched from {previous_mode} to OFF because "
                        "critical Victron entities are missing or have no valid state: "
                        f"{entity_details}.\n\n"
                        "Check these entities and their Victron connection. "
                        "Once they report valid states, select the desired control "
                        "mode again to resume operation."
                    ),
                    "notification_id": "victron_cc_safety_stop",
                },
                blocking=False,
            )
        elif not safe and in_startup_grace:
            remaining = (self._safety_startup_deadline - now).total_seconds()
            _LOGGER.debug(
                "Safety watchdog: critical entity unavailable during startup "
                "grace (%.0fs remaining) — tolerating",
                remaining,
            )

    def _step_decide(
        self, *, calculation: dict[str, float] | None = None,
    ) -> tuple[float | None, bool, str, float]:
        """Read the current price, pick an action, and compute the setpoint.

        The current price is read once here (in ct/kWh) so both the
        reduced-mode predicate and ``_apply_grid_feed_in`` see the same
        value in the same tick.
        """
        self._sample_grid_consumer()
        self._reserve_intervention = "none"
        self._reserve_grid_target = None
        if self.target_soc_mode and self._decision_mode != MODE_OFF:
            soc = self._get_battery_soc()
            if soc <= self.min_soc:
                self._peak_min_soc_blocked = True
            elif soc > self.min_soc + self.soc_hysteresis:
                self._peak_min_soc_blocked = False
        self._update_peak_state()
        current_price_ct = self._get_current_price_ct()
        is_reduced = self._is_reduced_feed_in_mode(current_price_ct)
        live_action = self._determine_action()
        action = self._resolve_published_action(live_action)
        self._sample_battery_feedback(action)
        if self.control_mode == MODE_OFF:
            # OFF writes idle directly, bypassing the normal setpoint limits.
            setpoint = self.idle_setpoint
            if calculation is not None:
                calculation.update(
                    setting_w=setpoint, pv_charge_w=0.0, surplus_w=0.0,
                    grid_consumer_w=0.0, battery_feedback_w=0.0, limits_w=0.0,
                )
        else:
            setpoint = self._compute_setpoint(
                action, is_reduced=is_reduced, calculation=calculation
            )
            if self.target_soc_mode:
                action, setpoint = self._reserve_decision(
                    action, setpoint, live_action, is_reduced, calculation
                )
                if self._reserve_grid_target is not None and self._battery_action == ACTION_CHARGE:
                    self._battery_target = setpoint
        return current_price_ct, is_reduced, action, setpoint

    async def _step_apply_setpoint(
        self, action: str, setpoint: float, calculation: dict[str, float] | None = None,
    ) -> tuple[str, float | None]:
        """Maintain the permanent idle fallback and refresh active RAM control."""
        before = self._setpoint_inputs()
        fallback_ready = await self._ensure_idle_fallback()
        if self._shutdown_requested:
            return action, setpoint
        # The fallback await can invalidate the safety or consumer decision.
        if before != self._setpoint_inputs():
            await self._step_safety()
            _, _, action, setpoint = self._step_decide(calculation=calculation)
        reserve_write = self._reserve_grid_target is not None or self._applied_reserve
        desired = (action, setpoint)
        minimum, maximum = self._target_soc_limits(ACTION_IDLE)
        if self.control_mode == MODE_OFF or self._get_battery_soc() is None or not fallback_ready:
            self._reserve_intervention = "none"
            self._reserve_grid_target = None
            action = ACTION_IDLE
            setpoint = max(minimum, min(self.idle_setpoint, maximum))
            if reserve_write and calculation is not None:
                calculation.clear()
        if self._applied_reserve or self.target_soc_mode or self.control_mode == MODE_OFF:
            low, high = self._ram_bounds(configured=self.control_mode != MODE_OFF)
            if not low <= setpoint <= high:
                self._peak_control_status, self._peak_control_reason = "limited", "setpoint_bounds"
                self._reserve_intervention = "none"
                self._reserve_grid_target = setpoint = max(low, min(high, setpoint))
                reserve_write = True
                if calculation is not None:
                    calculation.clear()
        # A failed or unconfirmed flash write may still fall back to unsafe power.
        protect_fallback = (
            (not fallback_ready or self._permanent_waiting_readback)
            and (math.isfinite(minimum) or math.isfinite(maximum))
        )
        active = self.control_mode != MODE_OFF and (
            action != ACTION_IDLE or setpoint != self.idle_setpoint or protect_fallback or self._reserve_grid_target is not None
        )
        if action == ACTION_IDLE and self._reserve_grid_target is None and self._battery_baseline is not None:
            # A failed permanent fallback invalidates the active RAM baseline.
            context = self._battery_action
            self._reset_battery_feedback()
            self._battery_action = context
            self._battery_feedback_status = "waiting"
        written = False
        if active:
            self._idle_correction_pending = True
            due = self._ram_refresh_due or self._last_ram_write is None or (
                self.hass.loop.time() - self._last_ram_write >= RAM_REFRESH_SECONDS
            )
            # Idle with a consumer/limit adjustment is still active control.
            written = await self._apply_setpoint(setpoint, action=None if action == ACTION_IDLE else action, force=due)
        else:
            state = self.hass.states.get(self._ac_grid_setpoint_entity)
            try:
                current = float(state.state) if state is not None else None
            except (ValueError, TypeError):
                current = None
            needs_idle = (
                self._idle_correction_pending
                or self._last_applied_setpoint != setpoint
                or (current is not None and current != setpoint)
                or self._grid_consumer_clear_pending
                or self._battery_clear_pending
                or self._applied_reserve
            )
            if needs_idle:
                self._idle_correction_pending = True
                written = await self._apply_setpoint(setpoint, action=ACTION_IDLE, force=True)
                if written:
                    self._idle_correction_pending = False
            self._ram_refresh_due = False
        self._schedule_ram_refresh(active or self._idle_correction_pending or not fallback_ready)
        if not reserve_write:
            return desired
        if written:
            return self._applied_action, self._last_applied_setpoint
        # A rejected write or a skipped keepalive can confirm only what RAM reads back.
        current = self._get_entity_float(self.ac_grid_setpoint_entity)
        if current is None or not math.isfinite(current):
            current = None
        confirmed = current is not None and current == self._last_applied_setpoint
        self._reserve_intervention = self._applied_intervention if confirmed else "none"
        action = self._applied_action if confirmed else ACTION_IDLE
        if calculation is not None and (action, current) != desired:
            calculation.clear()
        return action, current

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
        setpoint: float | None,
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
            desired_action=action,
            target_setpoint=setpoint,
            reserve_intervention=self._reserve_intervention,
            peak_allowance_w=self._peak_allowance,
            peak_control_status=self._peak_control_status,
            peak_control_reason=self._peak_control_reason,
            setpoint_calculation=(
                calculation if calculation
                and all(math.isfinite(value) for value in calculation.values())
                else None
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
            grid_feed_in_active=feed_in_active,
            applied_max_grid_feed_in=applied_feed_in,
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
            discharge_solar_only=self._discharge_solar_only,
            discharge_blocked_by_soc=self._discharge_blocked_by_soc,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def async_request_refresh(self) -> None:
        """Entity restore callbacks can request refreshes before the controls are ready."""
        if self._control_ready:
            await super().async_request_refresh()

    async def async_refresh(self) -> None:
        if self._control_ready:
            await super().async_refresh()

    async def async_setup(self) -> None:
        """Set up event listeners for state changes and time triggers."""
        # Track changes to the Victron entities we read
        entities_to_watch = [
            self._battery_soc_entity,
            self._grid_setpoint_entity,
            self._ac_grid_setpoint_entity,
            self.epex_spot_entity,
        ]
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
            """Handle state changes of tracked entities."""
            if self.solar_surplus_entity and event and event.data["entity_id"] == self.solar_surplus_entity:
                self._record_reserve_power(self.solar_surplus_entity, event.data["new_state"])
            self.hass.async_create_task(self.async_request_refresh())

        self._unsub_listeners.append(
            async_track_state_change_event(
                self.hass, entities_to_watch, _state_changed
            )
        )
        self._listen_grid_consumer()
        self._listen_battery_power()
        self._listen_grid_power()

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
            self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop)
        )

        # Restore the plan before enabling saves or applying a tariff edit.
        # Ordinary restarts keep the stored schedule.
        async with self._control_lock:
            replan = await self._async_load_schedule()
        if self._shutdown_requested:
            return

        # All controls and history entities have restored before the first device write.
        self._control_ready = True
        if replan:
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
        self._schedule_ram_refresh(False)
        self._clear_grid_consumer_offset()
        self._reset_battery_feedback()
        if self._grid_power_unsub is not None:
            self._grid_power_unsub()
            self._grid_power_unsub = None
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
        self._safety_startup_deadline = None
        await self.forecast_coordinator.async_shutdown()
        async with self._debounced_refresh.async_lock():
            async with self._control_lock:
                await self._async_reconcile_discharge(shutdown=True)
                await self._ensure_idle_fallback()
                self._reserve_grid_target = None
                self._reserve_intervention = "none"
                self._idle_correction_pending = True
                low, high = self._ram_bounds(configured=False)
                if low <= high and await self._apply_setpoint(
                    max(low, min(high, self.idle_setpoint)), action=ACTION_IDLE, force=True
                ):
                    self._idle_correction_pending = False
        await asyncio.gather(*self._schedule_save_tasks)
        if self._tariff_save_task is not None:
            await self._tariff_save_task
        if self._discharge_release_pending and not self._discharge_may_be_applied:
            if self.hass.state is CoreState.stopping:
                # HA Store buffers saves until final_write, so verify the release there.
                self.hass.bus.async_listen_once(
                    EVENT_HOMEASSISTANT_FINAL_WRITE, self._async_clear_discharge_obligation,
                )
            else:
                await self._async_clear_discharge_obligation()
