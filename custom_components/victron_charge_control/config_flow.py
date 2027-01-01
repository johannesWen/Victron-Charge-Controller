"""Config flow for Victron Charge Control."""

from __future__ import annotations

import math
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.translation import async_translate_state
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SOC_RECOVERY_OFFSET,
    CONF_SOC_RECOVERY_TARGET_OFFSET,
    CONF_EPEX_SPOT_ENTITY,
    CONF_EPEX_EXPORT_ENTITY,
    CONF_GRID_CONSUMPTION_ENTITY,
    CONF_GRID_CONSUMER_ENTITY,
    CONF_GRID_FEED_IN_ENERGY_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_IDLE_SETPOINT_LIMIT,
    CONF_IMPORT_PRICE_FORMULA,
    CONF_EXPORT_PRICE_FORMULA,
    CONF_POWER_LIMIT,
    CONF_SAFETY_STARTUP_GRACE_SECONDS,
    CONF_SOLAR_SURPLUS_ENTITY,
    CONF_USE_SOLCAST_FORECAST,
    DEFAULT_IDLE_SETPOINT_LIMIT,
    DEFAULT_POWER_LIMIT,
    DEFAULT_SOC_RECOVERY_OFFSET,
    DEFAULT_SOC_RECOVERY_TARGET_OFFSET,
    DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
    DOMAIN,
    CONTROL_MODES,
    MODE_OFF,
    CONF_REPLAN_TARIFFS,
    TARIFF_FORMULAS,
)
from .epex import normalize_price_intervals
from .migration import async_bind_entry, requires_manual_activation
from .tariffs import validated_formula
from .victron import is_gx_entry
from .victron.config_flow import DETAILS_PLACEHOLDERS, GXConfigFlow, ReviewStep
from .victron.runtime import control_target, prepare_replacement

FORMULA_KEYS = tuple(TARIFF_FORMULAS.values())
PRICE_SENSORS = (CONF_EPEX_SPOT_ENTITY, CONF_EPEX_EXPORT_ENTITY)
ENERGY_SENSORS = (CONF_GRID_CONSUMPTION_ENTITY, CONF_GRID_FEED_IN_ENERGY_ENTITY)
EXTERNAL_SENSORS = (
    CONF_GRID_POWER_ENTITY, *ENERGY_SENSORS, CONF_GRID_CONSUMER_ENTITY, CONF_SOLAR_SURPLUS_ENTITY,
)
RECOVERY_OFFSETS = (
    (CONF_SOC_RECOVERY_OFFSET, DEFAULT_SOC_RECOVERY_OFFSET, 1),
    (CONF_SOC_RECOVERY_TARGET_OFFSET, DEFAULT_SOC_RECOVERY_TARGET_OFFSET, 0),
)
MAX_RECOVERY_OFFSET = 4


class _NumberSelector(selector.NumberSelector):
    """Keep JSON booleans from being coerced into numbers."""

    def __call__(self, data: Any) -> float:
        if isinstance(data, bool):
            raise vol.Invalid("Expected a number")
        return super().__call__(data)


LIMITS = (
    (CONF_POWER_LIMIT, DEFAULT_POWER_LIMIT, 1),
    (CONF_IDLE_SETPOINT_LIMIT, DEFAULT_IDLE_SETPOINT_LIMIT, 0),
)


def _sensor_fields(keys, required):
    return {
        (vol.Required(key) if key == required else vol.Optional(key)):
            selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))
        for key in keys
    }


def _sensor_errors(hass, values, keys):
    errors = {}
    for key in keys:
        if not (entity_id := values.get(key)):
            continue
        if not entity_id.startswith("sensor.") or not (state := hass.states.get(entity_id)):
            errors[key] = "entity_not_found"
            continue
        unit = state.attributes.get("unit_of_measurement")
        if key in PRICE_SENSORS:
            if unit is None:
                if not normalize_price_intervals(state.attributes):
                    errors[key] = "price_required"
            elif str(unit).lower() not in ("ct/kwh", "c/kwh", "cent/kwh", "eur/kwh", "€/kwh"):
                errors[key] = "price_required"
        elif key in ENERGY_SENSORS:
            if unit != "kWh":
                errors[key] = "energy_required"
        elif key == CONF_SOLAR_SURPLUS_ENTITY:
            if unit != "W":
                errors[key] = "watts_required"
        elif unit not in ("W", "kW"):
            errors[key] = "power_required"
    return errors


def valid_input_sources(hass, data: dict) -> bool:
    """Revalidate the wizard's HA inputs when a saved Repair resumes."""
    return bool(
        data.get(CONF_EPEX_SPOT_ENTITY)
        and (data["binding"].get("grid_source") != "external" or data.get(CONF_GRID_POWER_ENTITY))
        and not _sensor_errors(hass, data, (*PRICE_SENSORS, *EXTERNAL_SENSORS))
    )


def _replan_if_pricing_changed(entry: ConfigEntry, data: dict[str, Any]) -> None:
    """Replan once after the form reload has restored Auto and its fixed plan."""
    if any(entry.data.get(key) != data.get(key) for key in (
        *FORMULA_KEYS, CONF_EPEX_SPOT_ENTITY, CONF_EPEX_EXPORT_ENTITY,
    )):
        data[CONF_REPLAN_TARIFFS] = True


class _ControllerSettings:
    """Merge edits against the rates shown when this form opened."""

    _original_tariffs: dict[str, str] | None = None

    def _merge_tariffs(
        self, entry: ConfigEntry, submitted: dict[str, Any] | None, errors: dict[str, str],
    ) -> dict[str, str]:
        if submitted is None or self._original_tariffs is None:
            self._original_tariffs = {
                key: (entry.data.get(key) or "").strip() for key in FORMULA_KEYS
            }
            return {}

        unchanged = {}
        for key, original in self._original_tariffs.items():
            saved = entry.data.get(key) or ""
            current = saved.strip()
            proposed = submitted.get(key, "")
            if proposed in (original, current):
                unchanged[key] = saved
            elif current != original and key not in errors:
                errors[key] = "tariff_changed"
                # The field error lets the user explicitly retry their edit.
                self._original_tariffs[key] = current
        return unchanged

    @property
    def _options(self):
        return self._entry.options if self._entry else {}

    async def async_step_prices(self, user_input=None, *, retry=None):
        """Require a market source even when the import rate is fixed."""
        errors = retry or {}
        if user_input is not None:
            errors = _sensor_errors(self.hass, user_input, PRICE_SENSORS)
            for key in FORMULA_KEYS:
                if key in user_input:
                    try:
                        user_input[key] = validated_formula(user_input[key])
                    except (TypeError, ValueError):
                        errors[key] = "invalid_price_formula"
        # A GX service change may send us back here with a draft. Keep
        # comparing it against the rates originally shown to the operator.
        if self._entry and (user_input is not None or retry or self._original_tariffs is None):
            unchanged = self._merge_tariffs(self._entry, user_input, errors)
            if user_input is not None:
                user_input.update(unchanged)
        if user_input is not None and not errors:
            self._prices = {key: value for key, value in user_input.items() if value}
            self._reviewed_data = self._saved
            return await self.async_step_inputs()
        schema = vol.Schema({
            **_sensor_fields(PRICE_SENSORS, CONF_EPEX_SPOT_ENTITY),
            **{vol.Optional(key): selector.TextSelector() for key in FORMULA_KEYS},
        })
        return self.async_show_form(
            step_id="prices", errors=errors,
            description_placeholders=DETAILS_PLACEHOLDERS.copy(),
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input if user_input is not None else getattr(self, "_prices", self._saved),
            ),
        )

    async def async_step_inputs(self, user_input=None, *, retry=None):
        """Configure external overrides and preserve the operator's power ranges."""
        errors = retry or {}
        external = self._binding.get("grid_source") == "external"
        keys = EXTERNAL_SENSORS if external else EXTERNAL_SENSORS[1:]
        offsets = RECOVERY_OFFSETS if self._binding.get("recovery") else ()
        review_meters = self._entry and not is_gx_entry(self._entry) and any(
            self._saved.get(key) for key in ENERGY_SENSORS
        )
        if user_input is not None:
            errors = _sensor_errors(self.hass, user_input, keys)
            if review_meters and not user_input.pop("confirm_meters"):
                errors["confirm_meters"] = "review_meters"
            if (source := user_input.get(ENERGY_SENSORS[0])) and source == user_input.get(ENERGY_SENSORS[1]):
                errors[ENERGY_SENSORS[1]] = "distinct_meters"
            for key, _, minimum in (*offsets, *LIMITS):
                value = user_input[key]
                if not math.isfinite(value) or not value.is_integer() or value < minimum:
                    errors[key] = f"invalid_{key}"
                else:
                    user_input[key] = int(value)
            if not errors:
                self._inputs = user_input
                return await self.async_step_confirm()
        current = user_input if user_input is not None else getattr(self, "_inputs", {**self._saved, **self._options})
        fields = _sensor_fields(keys, CONF_GRID_POWER_ENTITY)
        if review_meters:
            fields[vol.Required("confirm_meters", default=False)] = bool
        for key, default, minimum in offsets:
            fields[vol.Required(key, default=current.get(key, self._saved.get(key, default)))] = _NumberSelector(
                selector.NumberSelectorConfig(min=minimum, max=MAX_RECOVERY_OFFSET, step=1)
            )
        for key, default, minimum in LIMITS:
            fields[vol.Required(key, default=current.get(key, default))] = _NumberSelector(
                selector.NumberSelectorConfig(
                    min=minimum, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="W",
                )
            )
        fields[vol.Required(CONF_USE_SOLCAST_FORECAST, default=current.get(CONF_USE_SOLCAST_FORECAST, True))] = bool
        return self.async_show_form(
            step_id="inputs", errors=errors,
            description_placeholders=DETAILS_PLACEHOLDERS.copy(),
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), current),
        )

    async def _check_inputs(self):
        """Recheck the HA sources and edits after the last network wait."""
        errors = _sensor_errors(self.hass, self._prices, PRICE_SENSORS)
        for key in (*PRICE_SENSORS, *FORMULA_KEYS):
            current = self._saved.get(key)
            if current not in (self._reviewed_data.get(key), self._prices.get(key)):
                errors[key] = "tariff_changed"
        if errors:
            return await self.async_step_prices(retry=errors)
        if errors := _sensor_errors(self.hass, self._inputs, EXTERNAL_SENSORS):
            return await self.async_step_inputs(retry=errors)
        return None

    def _settings(self, data: dict) -> tuple[dict, dict]:
        for key in (*PRICE_SENSORS, *FORMULA_KEYS, *EXTERNAL_SENSORS):
            data.pop(key, None)
        inputs = self._inputs.copy()
        options = dict(self._options)
        for key in (CONF_POWER_LIMIT, CONF_IDLE_SETPOINT_LIMIT, CONF_USE_SOLCAST_FORECAST):
            options[key] = inputs.pop(key)
        data.update(self._prices)
        data.update(inputs)
        if self._entry:
            _replan_if_pricing_changed(self._entry, data)
        return data, options


class VictronChargeControlConfigFlow(_ControllerSettings, GXConfigFlow, domain=DOMAIN):
    """Handle a config flow for Victron Charge Control."""

    VERSION = 1
    MINOR_VERSION = 3

    async def _reviewed(self, binding: dict, *, next_step: ReviewStep) -> ConfigFlowResult:
        if next_step == "prices":
            self._binding = binding
            return await self.async_step_prices()
        if retry := await self._check_inputs():
            return retry
        if next_step != "save":
            return self._show_confirmation()
        if self._reports.status(binding).guards != self._shown_guards or self._review_modes() != self._shown_modes:
            return self._show_confirmation(error="gx_checks_changed")
        data, options = self._settings(self._connection_data(binding))
        if self._entry and not is_gx_entry(self._entry):
            data["legacy_meters"] = {
                "import": self._saved.get(CONF_GRID_CONSUMPTION_ENTITY),
                "export": self._saved.get(CONF_GRID_FEED_IN_ENERGY_ENTITY),
            }
            if not await async_bind_entry(self.hass, self._entry, data, options):
                return self.async_abort(reason="migration_failed")
            if self._entry.data.get("pending_gx"):
                return self.async_abort(reason="review_override")
            return self.async_abort(reason="reconfigure_successful")
        if self._entry:
            if self._new_target:
                data["previous_mode"] = MODE_OFF
                if not await prepare_replacement(self.hass, self._entry, data, resolved=self._resolved):
                    return self._show_confirmation(error="replacement_blocked")
            return self.async_update_reload_and_abort(self._entry, data=data, options=options)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=f"Victron Charge Control ({self._gx['installation_id']})",
            data=data, options=options,
        )

    @property
    def _new_target(self):
        if not self._entry or not is_gx_entry(self._entry):
            return False
        return control_target(self._connection_data(self._binding)) != control_target(self._saved)

    async def async_step_confirm(self, user_input=None):
        """Inspect the GX again after editing inputs and once more before saving."""
        if user_input is None or user_input["refresh"]:
            return await self._validate(self._binding, next_step="confirm")
        self._resolved = user_input.get("resolved", False)
        return await self._validate(self._binding, next_step="save")

    def _mode_label(self, mode: str) -> str:
        """Use the same mode names as the controller select."""
        label = async_translate_state(self.hass, mode, "select", DOMAIN, "control_mode", None)
        return label if label != mode else mode.replace("_", " ").title()

    def _review_modes(self) -> tuple[str, str | None]:
        """Keep current operation separate from an optional v2 resume offer."""
        if not self._entry or self._new_target:
            return MODE_OFF, None
        if not is_gx_entry(self._entry) or requires_manual_activation(self._entry):
            return MODE_OFF, self._saved.get("previous_mode")
        coordinator = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id)
        return (coordinator.control_mode if coordinator else STATE_UNAVAILABLE), None

    def _migration_offer(self, previous: str | None) -> str:
        if previous in CONTROL_MODES and previous != MODE_OFF:
            return (
                f"\n\n**Saved v2 mode** · **{self._mode_label(previous)}**. "
                "Check Repairs for any old discharge override and the option to resume. "
                "A forced mode needs extra confirmation."
            )
        if self._saved.get("migration_pending"):
            return "\n\nCheck Repairs for any old discharge override."
        return ""

    def _show_confirmation(self, *, error=None):
        status = self._reports.status(self._binding)
        self._shown_guards = status.guards
        self._shown_modes = self._review_modes()
        mode, previous = self._shown_modes
        buy = self._prices[CONF_EPEX_SPOT_ENTITY]
        sell = self._prices.get(CONF_EPEX_EXPORT_ENTITY, buy)
        prices = (
            f"Import · {buy} · {self._prices.get(CONF_IMPORT_PRICE_FORMULA, 'price')}\n\n"
            f"Export · {sell} · {self._prices.get(CONF_EXPORT_PRICE_FORMULA, 'price')}"
        )
        external = [
            f"{label} · {self._inputs[key]}" for key, label in (
                (CONF_GRID_POWER_ENTITY, "External grid power"),
                (CONF_GRID_CONSUMPTION_ENTITY, "Import counter"),
                (CONF_GRID_FEED_IN_ENERGY_ENTITY, "Export counter"),
                (CONF_GRID_CONSUMER_ENTITY, "Grid Consumer"),
                (CONF_SOLAR_SURPLUS_ENTITY, "Solar surplus"),
            ) if key in self._inputs
        ]
        if self._inputs[CONF_USE_SOLCAST_FORECAST]:
            external.append("Solcast forecast")
        fields = {vol.Required("refresh", default=False): bool}
        if self._new_target:
            fields[vol.Required("resolved", default=False)] = bool
        return self.async_show_form(
            step_id="confirm",
            errors={"base": error} if error else {},
            data_schema=vol.Schema(fields),
            description_placeholders={
                "checked_at": dt_util.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
                "installation_id": self._gx["installation_id"],
                "old_target": f"Previous GX · {self._saved['installation_id']}" if self._new_target else "",
                "security": self._gx["security"],
                "power": str(self._inputs[CONF_POWER_LIMIT]),
                "idle": str(self._inputs[CONF_IDLE_SETPOINT_LIMIT]),
                "mode": self._mode_label(mode),
                "migration": self._migration_offer(previous),
                "prices": prices,
                "inputs": "\n\n".join(external) or "None",
                "recovery": "Enabled" if self._binding["recovery"] else "Disabled",
                "services": self._service_summary(self._binding),
                "grid": self._grid_summary(self._binding, status.grid_power),
                "guards": ", ".join(status.guards.conflicts) or status.guards.mode,
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Bind or reconnect the GX in place."""
        self._entry = self._get_reconfigure_entry()
        self._original = self._entry.data
        return await self.async_step_connect()

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> OptionsFlow:
        """Get the options flow handler."""
        return GXOptionsFlow()

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        """Set up new controllers through the direct GX connection."""
        return await self.async_step_connect(user_input)


class GXOptionsFlow(_ControllerSettings, OptionsFlow):
    """Safety settings for the direct connection."""

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        self._entry = self.config_entry
        if not is_gx_entry(self._entry):
            return self.async_abort(reason="migration_required")
        self._installation = self._entry.data["installation_id"]
        self._binding = self._entry.data.get("binding", {})
        choices = ["prices", "gx_watchdog"]
        runtime = getattr(self.config_entry, "runtime_data", None)
        if runtime and runtime.control.latched:
            self._stopped = runtime.control
            self._stop_id = runtime.control.stop_id
            choices.append("gx_release")
        return self.async_show_menu(step_id="init", menu_options=choices)

    @property
    def _saved(self):
        return self._entry.data

    async def async_step_confirm(self):
        """Apply changes together after both steps validate."""
        if self._installation != self._saved.get("installation_id") or self._binding != self._saved.get("binding", {}):
            return self.async_abort(reason="entry_changed")
        if retry := await self._check_inputs():
            return retry
        data, options = self._settings(dict(self._saved))
        self.hass.config_entries.async_update_entry(self._entry, data=data, options=options)
        self.hass.config_entries.async_schedule_reload(self._entry.entry_id)
        return self.async_create_entry(title="", data=options)

    async def async_step_gx_release(self, user_input=None) -> ConfigFlowResult:
        """Release only the safety stop shown in this options form."""
        control = self._stopped
        runtime = getattr(self.config_entry, "runtime_data", None)
        if (
            not runtime or runtime.control is not control or not control.latched
            or control.stop_id != self._stop_id
        ):
            return self.async_abort(reason="stop_changed")
        error = await runtime.release_stop(self._stop_id) if user_input is not None else None
        if error == "stop_changed":
            return self.async_abort(reason=error)
        if user_input is not None and not error:
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        return self.async_show_form(
            step_id="gx_release",
            errors={"base": error} if error else {},
            description_placeholders={
                "reason": control.reason,
                "blocker": control.blocker or "None",
                "cleanup": ", ".join(control.cleanup) or "None",
            },
            data_schema=vol.Schema({}),
        )

    async def async_step_gx_watchdog(self, user_input=None) -> ConfigFlowResult:
        """Change the next startup grace without resetting the running watchdog."""
        key = CONF_SAFETY_STARTUP_GRACE_SECONDS
        options = self.config_entry.options
        if user_input is not None and user_input[key].is_integer():
            return self.async_create_entry(title="", data={**options, key: int(user_input[key])})
        return self.async_show_form(
            step_id="gx_watchdog",
            errors={key: "whole_seconds"} if user_input is not None else {},
            data_schema=vol.Schema({
                vol.Required(key, default=options.get(key, DEFAULT_SAFETY_STARTUP_GRACE_SECONDS)):
                    _NumberSelector(selector.NumberSelectorConfig(
                        min=0, max=600, step=1, unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )),
            }),
        )
