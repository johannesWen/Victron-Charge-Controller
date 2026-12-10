"""Constants for the Victron Charge Control integration."""

from __future__ import annotations

DOMAIN = "victron_charge_control"

# --- Persistent storage ---
# v2 persists UTC interval bounds; ScheduleStore migrates dated v1 hours.
STORAGE_VERSION = 2
STORAGE_KEY_PREFIX = f"{DOMAIN}_schedule"

# --- Config entry keys (from config flow) ---
CONF_BATTERY_POWER_ENTITY = "battery_power_entity"
CONF_GRID_POWER_ENTITY = "grid_power_entity"
CONF_BATTERY_SOC_ENTITY = "battery_soc_entity"
CONF_GX_MINIMUM_SOC_ENTITY = "gx_minimum_soc_entity"
CONF_SOC_RECOVERY_OFFSET = "soc_recovery_offset"
CONF_SOC_RECOVERY_TARGET_OFFSET = "soc_recovery_target_offset"
CONF_GRID_SETPOINT_ENTITY = "grid_setpoint_entity"
CONF_AC_GRID_SETPOINT_ENTITY = "ac_grid_setpoint_entity"
CONF_EPEX_SPOT_ENTITY = "epex_spot_entity"
CONF_EPEX_EXPORT_ENTITY = "epex_export_entity"
CONF_IMPORT_PRICE_FORMULA = "import_price_formula"
CONF_EXPORT_PRICE_FORMULA = "export_price_formula"
CONF_MAX_GRID_FEED_IN_ENTITY = "max_grid_feed_in_entity"
CONF_MAX_DISCHARGE_POWER_ENTITY = "max_discharge_power_entity"
CONF_GRID_CONSUMPTION_ENTITY = "grid_consumption_entity"
CONF_GRID_CONSUMER_ENTITY = "grid_consumer_entity"
CONF_GRID_FEED_IN_ENERGY_ENTITY = "grid_feed_in_energy_entity"
CONF_SOLAR_SURPLUS_ENTITY = "solar_surplus_entity"
CONF_DC_COUPLED_PV_FEED_IN_ENTITY = "dc_coupled_pv_feed_in_entity"

# --- Config options keys ---
CONF_SAFETY_STARTUP_GRACE_SECONDS = "safety_startup_grace_seconds"
CONF_USE_SOLCAST_FORECAST = "use_solcast_forecast"
CONF_POWER_LIMIT = "power_limit"
CONF_IDLE_SETPOINT_LIMIT = "idle_setpoint_limit"
CONF_BUY_PRICE = "buy_price"
CONF_SELL_PRICE = "sell_price"
TARIFF_FORMULAS = {
    CONF_BUY_PRICE: CONF_IMPORT_PRICE_FORMULA,
    CONF_SELL_PRICE: CONF_EXPORT_PRICE_FORMULA,
}
CONF_REPLAN_TARIFFS = "replan_after_tariff_change"

# --- Control modes ---
MODE_OFF = "off"
MODE_AUTO = "auto"
MODE_MANUAL = "manual"
MODE_FORCE_CHARGE = "force_charge"
MODE_FORCE_DISCHARGE = "force_discharge"

CONTROL_MODES = [
    MODE_OFF,
    MODE_AUTO,
    MODE_MANUAL,
    MODE_FORCE_CHARGE,
    MODE_FORCE_DISCHARGE,
]

# --- Actions ---
ACTION_IDLE = "idle"
ACTION_CHARGE = "charge"
ACTION_PV_CHARGE = "pv_charge"
ACTION_DISCHARGE = "discharge"
ACTION_BLOCKED = "blocked"

# --- Fixed plans ---
# User-defined recurring hour-of-day patterns (charge/discharge/pv_charge)
# that extend and override the auto-planned hours for today + tomorrow.
# Plans are numbered starting at 1; the cap keeps the select entity and
# card UI bounded.
MAX_FIXED_PLANS = 8

# --- Defaults ---
DEFAULT_POWER_LIMIT = 15000
DEFAULT_IDLE_SETPOINT_LIMIT = 500
DEFAULT_MIN_SOC = 10.0
DEFAULT_SOC_RECOVERY_OFFSET = 2
DEFAULT_SOC_RECOVERY_TARGET_OFFSET = 1
DEFAULT_MAX_SOC = 95.0
DEFAULT_SOC_HYSTERESIS = 2.0
DEFAULT_CHARGE_POWER = 3000.0
DEFAULT_DISCHARGE_POWER = 3000.0
DEFAULT_IDLE_SETPOINT = 0.0
DEFAULT_MIN_GRID_SETPOINT = -5000.0
DEFAULT_MAX_GRID_SETPOINT = 5000.0
DEFAULT_CHEAPEST_HOURS = 4
DEFAULT_EXPENSIVE_HOURS = 4
DEFAULT_CHARGE_PRICE_THRESHOLD = 10.0
DEFAULT_DISCHARGE_PRICE_THRESHOLD = 20.0
DEFAULT_DEADBAND = 200.0
DEFAULT_BLOCKED_CHARGING_HOURS = [18, 19, 20, 21, 22, 23]
DEFAULT_BLOCKED_DISCHARGING_HOURS = [15, 16, 17]
DEFAULT_REPLAN_HOURS = [18]
DEFAULT_GRID_FEED_IN_PRICE_THRESHOLD = 0.0
DEFAULT_MAX_GRID_FEED_IN = 5000.0
DEFAULT_REDUCED_GRID_FEED_IN = 0.0
DEFAULT_PV_CHARGE_SHARE = 100.0

# How long a new desired action must persist before it is published/applied.
# Acts as a debounce: short, transient flips of the decision engine (e.g. a
# noisy SOC reading bouncing across a limit) are absorbed and never reach
# the grid setpoint or the dashboard. 30s is long enough to swallow a single
# 60s-coordinator-cadence flap and short enough that a genuine schedule
# transition (cheap hour starting, etc.) feels instant to the user.
DEFAULT_ACTION_CONFIRM_SECONDS = 30.0

# Grace period (seconds) after HA startup during which the safety watchdog
# tolerates unavailable critical entities. The first coordinator refresh
# typically runs before all upstream integrations (Victron Venus, etc.) have
# published a real state, so without a grace window the watchdog would
# spuriously switch the system to OFF on every Home Assistant restart.
# The deadline is cleared early on the first tick where all critical entities
# report a real state, so a healthy startup exits the grace period almost
# immediately.
DEFAULT_SAFETY_STARTUP_GRACE_SECONDS = 90

# --- Bundled Lovelace card ---
# Served under /api/<domain>/... which is the established namespace for
# integration-served static assets (used by esphome, assist_satellite, HACS,
# etc.). /static/ is reserved for Home Assistant's own frontend assets.
CARD_FILE_NAME = "victron-charge-controller-card.js"
CARD_URL_PATH = f"/api/{DOMAIN}/{CARD_FILE_NAME}"
CARD_REGISTERED_KEY = "card_registered"

# --- Update interval ---
UPDATE_INTERVAL_SECONDS = 60
# Explicit operating assumption; the Venus OS 3.85 RAM timeout is unverified.
RAM_REFRESH_SECONDS = 5

# --- EPEX data attribute keys (mampfes/ha-epex-spot) ---
EPEX_ATTR_DATA = "data"
EPEX_KEY_START_TIME = "start_time"
EPEX_KEY_END_TIME = "end_time"
EPEX_KEY_PRICE = "price_ct_per_kwh"
# Alternative price key (EUR/kWh, used by some integrations)
EPEX_KEY_PRICE_EUR = "price_per_kwh"
