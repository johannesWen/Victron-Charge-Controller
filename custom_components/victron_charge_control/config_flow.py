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
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AC_GRID_SETPOINT_ENTITY,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_GX_MINIMUM_SOC_ENTITY,
    CONF_SOC_RECOVERY_OFFSET,
    CONF_SOC_RECOVERY_TARGET_OFFSET,
    CONF_DC_COUPLED_PV_FEED_IN_ENTITY,
    CONF_EPEX_SPOT_ENTITY,
    CONF_EPEX_EXPORT_ENTITY,
    CONF_GRID_CONSUMPTION_ENTITY,
    CONF_GRID_CONSUMER_ENTITY,
    CONF_GRID_FEED_IN_ENERGY_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_GRID_SETPOINT_ENTITY,
    CONF_IDLE_SETPOINT_LIMIT,
    CONF_MAX_GRID_FEED_IN_ENTITY,
    CONF_MAX_DISCHARGE_POWER_ENTITY,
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
    CONF_REPLAN_TARIFFS,
    TARIFF_FORMULAS,
)
from .tariffs import validated_formula
from .victron import is_gx_entry
from .victron.config_flow import GXConfigFlow
from .writable_entities import writable_entity_conflicts

REQUIRED_ENTITY_KEYS = (
    CONF_AC_GRID_SETPOINT_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_GRID_SETPOINT_ENTITY,
    CONF_EPEX_SPOT_ENTITY,
    CONF_MAX_GRID_FEED_IN_ENTITY,
)

OPTIONAL_ENTITY_KEYS = (
    CONF_GX_MINIMUM_SOC_ENTITY,
    CONF_EPEX_EXPORT_ENTITY,
    CONF_BATTERY_POWER_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_MAX_DISCHARGE_POWER_ENTITY,
    CONF_GRID_CONSUMPTION_ENTITY,
    CONF_GRID_CONSUMER_ENTITY,
    CONF_GRID_FEED_IN_ENERGY_ENTITY,
    CONF_SOLAR_SURPLUS_ENTITY,
    CONF_DC_COUPLED_PV_FEED_IN_ENTITY,
)

FORMULA_KEYS = tuple(TARIFF_FORMULAS.values())
OPTIONAL_DATA_KEYS = OPTIONAL_ENTITY_KEYS + FORMULA_KEYS + (
    CONF_SOC_RECOVERY_OFFSET, CONF_SOC_RECOVERY_TARGET_OFFSET,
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


def _recovery_fields(current: dict[str, Any]) -> dict:
    fields = {
        vol.Optional(
            CONF_GX_MINIMUM_SOC_ENTITY,
            description={"suggested_value": current.get(CONF_GX_MINIMUM_SOC_ENTITY)},
        ): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["number", "sensor", "input_number"]),
        ),
    }
    for key, default, minimum in RECOVERY_OFFSETS:
        field = vol.Optional(key, description={"suggested_value": current.get(key, default)})
        fields[field] = _NumberSelector(
            selector.NumberSelectorConfig(min=minimum, max=MAX_RECOVERY_OFFSET, step=1)
        )
    return fields


def _pricing_fields(current: dict[str, Any]) -> dict:
    fields = {
        CONF_EPEX_EXPORT_ENTITY: selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor"),
        ),
        **{key: selector.TextSelector() for key in FORMULA_KEYS},
    }
    return {
        vol.Optional(key, description={"suggested_value": current.get(key)}): field
        for key, field in fields.items()
    }

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_AC_GRID_SETPOINT_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="number"),
        ),
        vol.Required(CONF_BATTERY_SOC_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor"),
        ),
        **_recovery_fields({}),
        vol.Required(CONF_GRID_SETPOINT_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="number"),
        ),
        vol.Required(CONF_EPEX_SPOT_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor"),
        ),
        **_pricing_fields({}),
        vol.Required(CONF_MAX_GRID_FEED_IN_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="number"),
        ),
        vol.Optional(CONF_MAX_DISCHARGE_POWER_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="number"),
        ),
        vol.Optional(CONF_GRID_CONSUMPTION_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor"),
        ),
        vol.Optional(CONF_BATTERY_POWER_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="power"),
        ),
        vol.Optional(CONF_GRID_POWER_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="power"),
        ),
        vol.Optional(CONF_GRID_CONSUMER_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="power"),
        ),
        vol.Optional(CONF_GRID_FEED_IN_ENERGY_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor"),
        ),
        vol.Optional(CONF_SOLAR_SURPLUS_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="power"),
        ),
        vol.Optional(CONF_DC_COUPLED_PV_FEED_IN_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="switch"),
        ),
    }
)


def _clean_entity_data(user_input: dict[str, Any]) -> dict[str, Any]:
    """Drop blank optional entity selectors before storing config entry data."""
    return {
        key: value
        for key, value in user_input.items()
        if key not in OPTIONAL_DATA_KEYS or value not in (None, "")
    }


def _replan_if_pricing_changed(entry: ConfigEntry, data: dict[str, Any]) -> None:
    """Replan once after the form reload has restored Auto and its fixed plan."""
    if any(entry.data.get(key) != data.get(key) for key in (
        *FORMULA_KEYS, CONF_EPEX_SPOT_ENTITY, CONF_EPEX_EXPORT_ENTITY,
    )):
        data[CONF_REPLAN_TARIFFS] = True


def _validate_entities(hass: Any, user_input: dict[str, Any]) -> dict[str, str]:
    """Validate entity references and normalize the submitted formula text."""
    errors: dict[str, str] = {}
    for key, _, minimum in RECOVERY_OFFSETS:
        if key not in user_input:
            continue
        offset = user_input[key]
        if isinstance(offset, bool) or offset not in range(minimum, MAX_RECOVERY_OFFSET + 1):
            errors[key] = f"invalid_{key}"
        else:
            user_input[key] = int(offset)
    for key in FORMULA_KEYS:
        try:
            if key in user_input:
                user_input[key] = validated_formula(user_input[key] or "")
        except (TypeError, ValueError):
            errors[key] = "invalid_price_formula"
    for key in REQUIRED_ENTITY_KEYS:
        entity_id = user_input.get(key)
        state = hass.states.get(entity_id) if entity_id else None
        if state is None:
            errors[key] = "entity_not_found"

    for key in OPTIONAL_ENTITY_KEYS:
        entity_id = user_input.get(key)
        if not entity_id:
            continue
        state = hass.states.get(entity_id)
        if state is None:
            errors[key] = "entity_not_found"
        elif key == CONF_GX_MINIMUM_SOC_ENTITY and state.attributes.get("unit_of_measurement") not in (None, "%"):
            errors[key] = "soc_percentage_required"

    for key, error in ((CONF_BATTERY_POWER_ENTITY, "battery_power_required"),
                       (CONF_GRID_POWER_ENTITY, "grid_power_required")):
        entity = user_input.get(key)
        if not entity:
            continue
        state = hass.states.get(entity)
        if (
            not isinstance(entity, str)
            or not entity.startswith("sensor.")
            or (state is not None and (
                state.attributes.get("device_class") != "power"
                or state.attributes.get("unit_of_measurement") not in ("W", "kW")
            ))
        ):
            errors[key] = error
    grid_entity = user_input.get(CONF_GRID_POWER_ENTITY)
    if grid_entity and grid_entity == user_input.get(CONF_BATTERY_POWER_ENTITY):
        errors[CONF_GRID_POWER_ENTITY] = "distinct_power_sources"

    errors.update(writable_entity_conflicts(user_input))
    ram_entity = user_input.get(CONF_AC_GRID_SETPOINT_ENTITY, "")
    if not isinstance(ram_entity, str) or not ram_entity.startswith("number."):
        errors[CONF_AC_GRID_SETPOINT_ENTITY] = "number_required"

    discharge_entity = user_input.get(CONF_MAX_DISCHARGE_POWER_ENTITY)
    if discharge_entity and (
        not isinstance(discharge_entity, str) or not discharge_entity.startswith("number.")
    ):
        errors[CONF_MAX_DISCHARGE_POWER_ENTITY] = "number_required"

    return errors


class _TariffForm:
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


class VictronChargeControlConfigFlow(_TariffForm, GXConfigFlow, domain=DOMAIN):
    """Handle a config flow for Victron Charge Control."""

    VERSION = 1
    MINOR_VERSION = 2

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Add the RAM actuator without replacing the entry or stored plan."""
        entry = self._get_reconfigure_entry()
        if is_gx_entry(entry):
            self._entry = entry
            return await self.async_step_connect()
        errors = {}
        data = None
        if user_input is not None:
            data = {
                **{key: value for key, value in entry.data.items() if key not in OPTIONAL_DATA_KEYS},
                **user_input,
            }
            errors = _validate_entities(self.hass, data)
        tariffs = self._merge_tariffs(entry, data, errors)
        if data is not None and not errors:
            data = _clean_entity_data({**data, **tariffs})
            _replan_if_pricing_changed(entry, data)
            return self.async_update_reload_and_abort(entry, data=data)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_DATA_SCHEMA, entry.data if data is None else data
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> OptionsFlow:
        """Get the options flow handler."""
        if is_gx_entry(config_entry):
            return GXOptionsFlow()
        return VictronChargeControlOptionsFlow(config_entry)

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        """Choose local GX monitoring or the existing entity controller."""
        return self.async_show_menu(step_id="user", menu_options=["connect", "entities"])

    async def async_step_entities(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Handle the initial step — select Victron & EPEX entities."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Prevent duplicate entries
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()

            errors = _validate_entities(self.hass, user_input)

            if not errors:
                return self.async_create_entry(
                    title="Victron Charge Control",
                    data=_clean_entity_data(user_input),
                )

        return self.async_show_form(
            step_id="entities",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_DATA_SCHEMA, user_input or {}),
            errors=errors,
        )


class GXOptionsFlow(OptionsFlow):
    """Safety settings for the direct connection."""

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        runtime = getattr(self.config_entry, "runtime_data", None)
        if runtime and runtime.control.latched:
            self._stopped = runtime.control
            self._stop_id = runtime.control.stop_id
            return await self.async_step_gx_safety()
        return await self.async_step_gx_watchdog()

    async def async_step_gx_safety(self, user_input=None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="gx_safety", menu_options=["gx_watchdog", "gx_release"],
        )

    async def async_step_gx_release(self, user_input=None) -> ConfigFlowResult:
        """Only explicit confirmation in the options UI can clear the latch."""
        control = self._stopped
        if user_input is not None:
            await control.flush()
        runtime = getattr(self.config_entry, "runtime_data", None)
        if (
            not runtime or runtime.control is not control or not control.latched
            or control.stop_id is not self._stop_id
        ):
            return self.async_abort(reason="stop_changed")
        if user_input is not None and control.release():
            await control.flush()
            if control.latched or getattr(self.config_entry, "runtime_data", None) is not runtime:
                return self.async_abort(reason="stop_changed")
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        return self.async_show_form(
            step_id="gx_release",
            errors={"base": "release_blocked"} if user_input is not None else {},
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


class VictronChargeControlOptionsFlow(_TariffForm, OptionsFlow):
    """Handle options flow — allows changing entities after setup."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Manage the options — same entity selectors, pre-filled with current values."""
        errors = _validate_entities(self.hass, user_input) if user_input is not None else {}
        tariffs = self._merge_tariffs(self._config_entry, user_input, errors)

        if user_input is not None:
            limits = {}
            for key, default, minimum in (
                (CONF_POWER_LIMIT, DEFAULT_POWER_LIMIT, 1),
                (CONF_IDLE_SETPOINT_LIMIT, DEFAULT_IDLE_SETPOINT_LIMIT, 0),
            ):
                raw_value = user_input.get(key, self._config_entry.options.get(key, default))
                try:
                    value = float(raw_value)
                    if (
                        isinstance(raw_value, bool)
                        or not math.isfinite(value)
                        or not value.is_integer()
                        or value < minimum
                    ):
                        raise ValueError
                    limits[key] = int(value)
                except (ValueError, TypeError, OverflowError):
                    errors[key] = f"invalid_{key}"

            if not errors:
                # Keep user options separate from entity references.
                data_update = {
                    key: value
                    for key, value in user_input.items()
                    if key not in (
                        CONF_SAFETY_STARTUP_GRACE_SECONDS, CONF_USE_SOLCAST_FORECAST,
                        CONF_POWER_LIMIT, CONF_IDLE_SETPOINT_LIMIT,
                    )
                }
                # Cleared optional selectors are omitted from the submitted form.
                current_data = {
                    key: value
                    for key, value in self._config_entry.data.items()
                    if key not in OPTIONAL_DATA_KEYS
                }
                options = {
                    **self._config_entry.options,
                    **limits,
                    CONF_USE_SOLCAST_FORECAST: user_input.get(
                        CONF_USE_SOLCAST_FORECAST,
                        self._config_entry.options.get(CONF_USE_SOLCAST_FORECAST, True),
                    ),
                    CONF_SAFETY_STARTUP_GRACE_SECONDS: int(
                        user_input.get(
                            CONF_SAFETY_STARTUP_GRACE_SECONDS,
                            self._config_entry.options.get(
                                CONF_SAFETY_STARTUP_GRACE_SECONDS,
                                DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
                            ),
                        )
                    ),
                }
                data = _clean_entity_data({**current_data, **data_update, **tariffs})
                _replan_if_pricing_changed(self._config_entry, data)
                self.hass.config_entries.async_update_entry(
                    self._config_entry,
                    data=data,
                    options=options,
                )
                # Retry failed setup even if a previous submission already saved these values.
                self.hass.config_entries.async_schedule_reload(self._config_entry.entry_id)
                return self.async_create_entry(title="", data=options)

        # Pre-fill with current values
        current = user_input if user_input is not None else self._config_entry.data
        current_options = {**self._config_entry.options, **(user_input or {})}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_AC_GRID_SETPOINT_ENTITY,
                    default=current.get(CONF_AC_GRID_SETPOINT_ENTITY, ""),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="number"),
                ),
                vol.Required(
                    CONF_BATTERY_SOC_ENTITY,
                    default=current.get(CONF_BATTERY_SOC_ENTITY, ""),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor"),
                ),
                **_recovery_fields(current),
                vol.Required(
                    CONF_GRID_SETPOINT_ENTITY,
                    default=current.get(CONF_GRID_SETPOINT_ENTITY, ""),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="number"),
                ),
                vol.Required(
                    CONF_EPEX_SPOT_ENTITY,
                    default=current.get(CONF_EPEX_SPOT_ENTITY, ""),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor"),
                ),
                **_pricing_fields(current),
                vol.Required(
                    CONF_MAX_GRID_FEED_IN_ENTITY,
                    default=current.get(CONF_MAX_GRID_FEED_IN_ENTITY, ""),
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="number"),
                ),
                vol.Optional(
                    CONF_MAX_DISCHARGE_POWER_ENTITY,
                    description={"suggested_value": current.get(CONF_MAX_DISCHARGE_POWER_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="number"),
                ),
                vol.Optional(
                    CONF_GRID_CONSUMPTION_ENTITY,
                    description={"suggested_value": current.get(CONF_GRID_CONSUMPTION_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor"),
                ),
                vol.Optional(
                    CONF_BATTERY_POWER_ENTITY,
                    description={"suggested_value": current.get(CONF_BATTERY_POWER_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", device_class="power"),
                ),
                vol.Optional(
                    CONF_GRID_POWER_ENTITY,
                    description={"suggested_value": current.get(CONF_GRID_POWER_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", device_class="power"),
                ),
                vol.Optional(
                    CONF_GRID_CONSUMER_ENTITY,
                    description={"suggested_value": current.get(CONF_GRID_CONSUMER_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", device_class="power"),
                ),
                vol.Optional(
                    CONF_GRID_FEED_IN_ENERGY_ENTITY,
                    description={"suggested_value": current.get(CONF_GRID_FEED_IN_ENERGY_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor"),
                ),
                vol.Optional(
                    CONF_SOLAR_SURPLUS_ENTITY,
                    description={"suggested_value": current.get(CONF_SOLAR_SURPLUS_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", device_class="power"),
                ),
                vol.Optional(
                    CONF_DC_COUPLED_PV_FEED_IN_ENTITY,
                    description={"suggested_value": current.get(CONF_DC_COUPLED_PV_FEED_IN_ENTITY)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="switch"),
                ),
                vol.Optional(
                    CONF_POWER_LIMIT,
                    default=current_options.get(CONF_POWER_LIMIT, DEFAULT_POWER_LIMIT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, step=1, unit_of_measurement="W",
                        mode=selector.NumberSelectorMode.BOX,
                    ),
                ),
                vol.Optional(
                    CONF_IDLE_SETPOINT_LIMIT,
                    default=current_options.get(CONF_IDLE_SETPOINT_LIMIT, DEFAULT_IDLE_SETPOINT_LIMIT),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, step=1, unit_of_measurement="W",
                        mode=selector.NumberSelectorMode.BOX,
                    ),
                ),
                vol.Optional(
                    CONF_USE_SOLCAST_FORECAST,
                    default=current_options.get(CONF_USE_SOLCAST_FORECAST, True),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_SAFETY_STARTUP_GRACE_SECONDS,
                    default=current_options.get(
                        CONF_SAFETY_STARTUP_GRACE_SECONDS,
                        DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=600,
                        step=10,
                        unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    ),
                ),
            }
        )

        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
        )
