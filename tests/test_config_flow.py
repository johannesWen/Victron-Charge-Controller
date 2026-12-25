"""Tests for the Victron Charge Control config flow."""

from __future__ import annotations

from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant import loader
from homeassistant.config_entries import ConfigEntries, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import InvalidData
from homeassistant.helpers import frame

from custom_components import victron_charge_control as integration

from custom_components.victron_charge_control.config_flow import (
    OPTIONAL_ENTITY_KEYS,
    VictronChargeControlConfigFlow,
    VictronChargeControlOptionsFlow,
)
from custom_components.victron_charge_control.const import (
    CONF_AC_GRID_SETPOINT_ENTITY,
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_SOC_ENTITY,
    CONF_DC_COUPLED_PV_FEED_IN_ENTITY,
    CONF_EPEX_EXPORT_ENTITY,
    CONF_EPEX_SPOT_ENTITY,
    CONF_EXPORT_PRICE_FORMULA,
    CONF_GRID_CONSUMPTION_ENTITY,
    CONF_GRID_CONSUMER_ENTITY,
    CONF_GRID_FEED_IN_ENERGY_ENTITY,
    CONF_GRID_POWER_ENTITY,
    CONF_GRID_SETPOINT_ENTITY,
    CONF_GX_MINIMUM_SOC_ENTITY,
    CONF_IDLE_SETPOINT_LIMIT,
    CONF_IMPORT_PRICE_FORMULA,
    CONF_MAX_DISCHARGE_POWER_ENTITY,
    CONF_MAX_GRID_FEED_IN_ENTITY,
    CONF_POWER_LIMIT,
    CONF_REPLAN_TARIFFS,
    CONF_SAFETY_STARTUP_GRACE_SECONDS,
    CONF_SOLAR_SURPLUS_ENTITY,
    CONF_USE_SOLCAST_FORECAST,
    DEFAULT_IDLE_SETPOINT_LIMIT,
    DEFAULT_POWER_LIMIT,
    DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
    DOMAIN,
)

from .conftest import (
    MOCK_CONFIG_DATA,
    MOCK_CONFIG_DATA_WITH_COST,
    MOCK_CONFIG_DATA_WITH_DC_FEED_IN,
    MOCK_CONFIG_DATA_WITH_SOLAR,
    MockState,
)


CONTROL_ENTITIES = {
    **MOCK_CONFIG_DATA,
    CONF_MAX_DISCHARGE_POWER_ENTITY: "number.discharge_limit",
    CONF_DC_COUPLED_PV_FEED_IN_ENTITY: "switch.dc_feed_in",
}

WRITABLE_ENTITY_COLLISIONS = [
    (CONF_AC_GRID_SETPOINT_ENTITY, CONF_GRID_SETPOINT_ENTITY, "distinct_setpoints"),
    (CONF_MAX_GRID_FEED_IN_ENTITY, CONF_AC_GRID_SETPOINT_ENTITY, "distinct_feed_in_limit"),
    (CONF_MAX_GRID_FEED_IN_ENTITY, CONF_GRID_SETPOINT_ENTITY, "distinct_feed_in_limit"),
    (CONF_MAX_DISCHARGE_POWER_ENTITY, CONF_AC_GRID_SETPOINT_ENTITY, "distinct_discharge_limit"),
    (CONF_MAX_DISCHARGE_POWER_ENTITY, CONF_GRID_SETPOINT_ENTITY, "distinct_discharge_limit"),
    (CONF_MAX_DISCHARGE_POWER_ENTITY, CONF_MAX_GRID_FEED_IN_ENTITY, "distinct_discharge_limit"),
    (CONF_GX_MINIMUM_SOC_ENTITY, CONF_GRID_SETPOINT_ENTITY, "distinct_soc_reference"),
    (CONF_GX_MINIMUM_SOC_ENTITY, CONF_AC_GRID_SETPOINT_ENTITY, "distinct_soc_reference"),
    (CONF_GX_MINIMUM_SOC_ENTITY, CONF_MAX_GRID_FEED_IN_ENTITY, "distinct_soc_reference"),
    (CONF_GX_MINIMUM_SOC_ENTITY, CONF_MAX_DISCHARGE_POWER_ENTITY, "distinct_soc_reference"),
]


@pytest.fixture
async def flow_hass(tmp_path, monkeypatch):
    """Exercise HA entry and flow lifecycles without platforms or device I/O."""
    hass = HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    monkeypatch.setattr(frame._hass, "hass", hass)
    hass.config_entries = ConfigEntries(hass, {})
    hass.config.components.add(DOMAIN)
    loaded = MagicMock(domain=DOMAIN, is_built_in=False, single_config_entry=True)
    loaded.async_get_component = AsyncMock(return_value=integration)
    loaded.async_get_platform = AsyncMock()
    hass.data[loader.DATA_CUSTOM_COMPONENTS] = {DOMAIN: loaded}
    with (
        patch("homeassistant.loader.async_get_integration", return_value=loaded),
        patch("homeassistant.config_entries.async_process_deps_reqs", new_callable=AsyncMock),
        patch.object(hass.config_entries, "_async_schedule_save"),
        patch.object(hass.config_entries, "async_update_issues"),
        patch.object(hass.config_entries, "async_forward_entry_setups", new_callable=AsyncMock),
        patch.object(hass.config_entries, "async_unload_platforms", return_value=True),
        patch.object(integration, "async_register_commands"),
        patch.object(integration, "_async_register_card", new_callable=AsyncMock),
        patch.object(integration, "async_setup_services", new_callable=AsyncMock),
        patch.object(integration, "async_unload_services", new_callable=AsyncMock),
        patch.object(integration, "VictronChargeControlCoordinator") as coordinator,
    ):
        coordinator.return_value.async_setup = AsyncMock()
        coordinator.return_value.async_shutdown = AsyncMock()
        for entity_id in CONTROL_ENTITIES.values():
            hass.states.async_set(entity_id, "50")
        yield hass, coordinator
        await hass.async_block_till_done()
        await hass.async_stop()


@pytest.mark.parametrize("field,other,error", WRITABLE_ENTITY_COLLISIONS)
async def test_setup_rejects_duplicate_writable_entities(flow_hass, field, other, error):
    hass, coordinator = flow_hass
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    form = await manager.async_configure(form["flow_id"], {"next_step_id": "entities"})
    invalid = {**CONTROL_ENTITIES, field: CONTROL_ENTITIES[other]}

    result = await manager.async_configure(form["flow_id"], invalid)

    assert result["type"] == "form"
    assert result["errors"] == {field: error}
    assert not hass.config_entries.async_entries(DOMAIN)
    coordinator.assert_not_called()


async def test_recovery_setup_requires_a_soc_reference_and_whole_point_offset(flow_hass):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    form = await manager.async_configure(form["flow_id"], {"next_step_id": "entities"})
    entity = "number.gx_minimum"
    values = {**MOCK_CONFIG_DATA, "gx_minimum_soc_entity": entity, "soc_recovery_offset": 1.5}
    hass.states.async_set(entity, "20", {"unit_of_measurement": "W"})
    form = await manager.async_configure(form["flow_id"], values)
    assert form["errors"] == {
        "gx_minimum_soc_entity": "soc_percentage_required",
        "soc_recovery_offset": "invalid_soc_recovery_offset",
    }


@pytest.mark.parametrize(("route", "initial", "edited"), [("options", 4, 0), ("reconfigure", 0, 4)])
async def test_recovery_target_offset_in_setup_and_entry_edits(flow_hass, route, initial, edited):
    hass, _ = flow_hass
    key = "soc_recovery_target_offset"

    async def submit(manager, form, suggested, new):
        field = next(field for field in form["data_schema"].schema if field == key)
        assert field.description["suggested_value"] == suggested
        number = form["data_schema"].schema[field].serialize()["selector"]["number"]
        assert (number["min"], number["max"], number["step"]) == (0, 4, 1)
        for invalid in (-1, 5, False, True):
            with pytest.raises(InvalidData):
                await manager.async_configure(form["flow_id"], {**MOCK_CONFIG_DATA, key: invalid})
        form = await manager.async_configure(form["flow_id"], {**MOCK_CONFIG_DATA, key: 1.5})
        assert form["errors"] == {key: "invalid_soc_recovery_target_offset"}
        return await manager.async_configure(form["flow_id"], {**MOCK_CONFIG_DATA, key: new})

    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    form = await manager.async_configure(form["flow_id"], {"next_step_id": "entities"})
    result = await submit(manager, form, 1, initial)
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.data[key] == initial

    for saved, new in ((initial, edited), (edited, initial)):
        if route == "options":
            manager = hass.config_entries.options
            form = await manager.async_init(entry.entry_id)
        else:
            form = await manager.async_init(DOMAIN, context={"source": route, "entry_id": entry.entry_id})
        await submit(manager, form, saved, new)
        await hass.async_block_till_done()
        assert entry.data[key] == new


@pytest.mark.parametrize("route", ["options", "reconfigure"])
async def test_grid_feedback_meter_setup_replace_remove(flow_hass, route):
    hass, coordinator = flow_hass
    data = {**MOCK_CONFIG_DATA, CONF_BATTERY_POWER_ENTITY: "sensor.battery_power"}
    for entity, unit in (("sensor.battery_power", "W"), ("sensor.grid", "kW"),
                         ("sensor.new_grid", "W"), ("sensor.invalid", "Wh")):
        hass.states.async_set(entity, "0", {"device_class": "power", "unit_of_measurement": unit})
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "user"})
    form = await manager.async_configure(form["flow_id"], {"next_step_id": "entities"})
    assert CONF_GRID_POWER_ENTITY in form["data_schema"].schema
    for meter, error in (("sensor.battery_power", "distinct_power_sources"),
                         ("sensor.invalid", "grid_power_required")):
        form = await manager.async_configure(form["flow_id"], {**data, CONF_GRID_POWER_ENTITY: meter})
        assert form["errors"] == {CONF_GRID_POWER_ENTITY: error}
    result = await manager.async_configure(form["flow_id"], {**data, CONF_GRID_POWER_ENTITY: "sensor.grid"})
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.data[CONF_GRID_POWER_ENTITY] == "sensor.grid"

    for meter in ("sensor.new_grid", None):
        if route == "options":
            manager = hass.config_entries.options
            form = await manager.async_init(entry.entry_id)
        else:
            form = await manager.async_init(DOMAIN, context={"source": route, "entry_id": entry.entry_id})
        assert CONF_GRID_POWER_ENTITY in form["data_schema"].schema
        submitted = {**data, CONF_GRID_POWER_ENTITY: meter} if meter else data
        coordinator.reset_mock()
        await manager.async_configure(form["flow_id"], submitted)
        await hass.async_block_till_done()
        assert coordinator.call_args.args[1].data == submitted


@pytest.mark.parametrize("field,other,error", [
    *WRITABLE_ENTITY_COLLISIONS,
    (CONF_GX_MINIMUM_SOC_ENTITY, CONF_DC_COUPLED_PV_FEED_IN_ENTITY, "distinct_soc_reference"),
])
async def test_conflicting_saved_entry_requires_reconfiguration(flow_hass, field, other, error):
    hass, coordinator = flow_hass
    # Both price directions may use the same read-only sensor.
    valid = {**CONTROL_ENTITIES, CONF_EPEX_EXPORT_ENTITY: MOCK_CONFIG_DATA[CONF_EPEX_SPOT_ENTITY]}
    data = {**valid, field: valid[other]}
    entry = ConfigEntry(
        domain=DOMAIN, title="Victron Charge Control", data=data, options={},
        version=1, minor_version=2, source="user", unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}), subentries_data=None,
    )
    with patch.object(type(hass.services), "async_call") as service_call:
        await hass.config_entries.async_add(entry)

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.error_reason_translation_key == (
        "ram_setpoint_required" if error == "distinct_setpoints" else "writable_entity_conflict"
    )
    assert entry.data == data
    coordinator.assert_not_called()
    hass.config_entries.async_forward_entry_setups.assert_not_awaited()
    service_call.assert_not_called()

    manager = hass.config_entries.flow
    form = await manager.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    result = await manager.async_configure(form["flow_id"], valid)
    await hass.async_block_till_done()

    assert result["type"] == "abort"
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data == valid
    coordinator.assert_called_once()


@pytest.mark.parametrize("route", ["options", "reconfigure"])
@pytest.mark.parametrize("scenario", ["legacy", "data_only", "unchanged", "loaded"])
async def test_ram_recovery_reloads_once_after_saving(flow_hass, mock_store, route, scenario):
    """Both forms recover failed entries and reload loaded entries exactly once."""
    hass, coordinator = flow_hass
    data = {**MOCK_CONFIG_DATA, "custom_setting": 123}
    options = {
        CONF_POWER_LIMIT: 27000,
        CONF_IDLE_SETPOINT_LIMIT: 1250,
        CONF_USE_SOLCAST_FORECAST: True,
        CONF_SAFETY_STARTUP_GRACE_SECONDS: 45,
        "custom_option": "preserved",
    }
    if scenario != "loaded":
        data.pop(CONF_AC_GRID_SETPOINT_ENTITY)
    entry = ConfigEntry(
        domain=DOMAIN, title="Victron Charge Control", data=data,
        options={} if scenario == "legacy" else options,
        version=1, minor_version=1, source="user", unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}), subentries_data=None,
    )
    mock_store._data = {"charge_hours": [{"date": "2026-10-30", "hour": 12}]}
    await hass.config_entries.async_add(entry)
    if scenario != "loaded":
        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert entry.error_reason_translation_key == "ram_setpoint_required"
        coordinator.assert_not_called()
    else:
        assert entry.state is ConfigEntryState.LOADED
    if scenario == "unchanged":
        # A previous submission already saved the RAM entity but never retried setup.
        hass.config_entries.async_update_entry(entry, data={**data, **MOCK_CONFIG_DATA})
    coordinator.reset_mock()
    saved_options = dict(entry.options)
    submitted = dict(MOCK_CONFIG_DATA)
    if scenario == "loaded":
        submitted[CONF_BATTERY_SOC_ENTITY] = "sensor.new_soc"
        hass.states.async_set("sensor.new_soc", "50")
    if route == "options":
        submitted[CONF_SAFETY_STARTUP_GRACE_SECONDS] = 90 if scenario == "loaded" else 45
        if scenario == "loaded":
            submitted.update({CONF_POWER_LIMIT: 1200, CONF_IDLE_SETPOINT_LIMIT: 0})
        saved_options |= {
            CONF_POWER_LIMIT: submitted.get(CONF_POWER_LIMIT, saved_options.get(CONF_POWER_LIMIT, DEFAULT_POWER_LIMIT)),
            CONF_IDLE_SETPOINT_LIMIT: submitted.get(CONF_IDLE_SETPOINT_LIMIT, saved_options.get(CONF_IDLE_SETPOINT_LIMIT, DEFAULT_IDLE_SETPOINT_LIMIT)),
            CONF_USE_SOLCAST_FORECAST: True,
            CONF_SAFETY_STARTUP_GRACE_SECONDS: submitted[CONF_SAFETY_STARTUP_GRACE_SECONDS],
        }
        manager = hass.config_entries.options
        result = await manager.async_init(entry.entry_id)
    else:
        manager = hass.config_entries.flow
        result = await manager.async_init(
            DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
    assert result["type"] == "form"
    observed = []
    coordinator.side_effect = lambda _hass, current: (
        observed.append((dict(current.data), dict(current.options))) or coordinator.return_value
    )
    with patch.object(hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload) as reload:
        previous_data, previous_options = dict(entry.data), dict(entry.options)
        result = await manager.async_configure(
            result["flow_id"],
            {**submitted, CONF_AC_GRID_SETPOINT_ENTITY: MOCK_CONFIG_DATA[CONF_GRID_SETPOINT_ENTITY]},
        )
        assert result["type"] == "form"
        assert result["errors"] == {CONF_AC_GRID_SETPOINT_ENTITY: "distinct_setpoints"}
        assert entry.data == previous_data
        assert entry.options == previous_options
        reload.assert_not_called()
        result = await manager.async_configure(result["flow_id"], submitted)
        assert result["type"] == ("create_entry" if route == "options" else "abort")
        await hass.async_block_till_done()
        reload.assert_awaited_once_with(entry.entry_id)
    expected_data = {**MOCK_CONFIG_DATA, "custom_setting": 123}
    if scenario == "loaded":
        expected_data[CONF_BATTERY_SOC_ENTITY] = "sensor.new_soc"
    assert entry.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.data == expected_data
    assert entry.options == saved_options
    assert observed == [(expected_data, saved_options)]
    assert mock_store._data == {"charge_hours": [{"date": "2026-10-30", "hour": 12}]}
    assert not mock_store.save_calls


@pytest.mark.parametrize("key", [CONF_POWER_LIMIT, CONF_IDLE_SETPOINT_LIMIT])
@pytest.mark.parametrize("value", [1.5, float("nan"), float("inf")])
async def test_power_limit_validation_in_real_options_flow(flow_hass, key, value):
    hass, _coordinator = flow_hass
    entry = ConfigEntry(
        domain=DOMAIN, title="Victron Charge Control", data=MOCK_CONFIG_DATA,
        options={CONF_POWER_LIMIT: 27000, CONF_IDLE_SETPOINT_LIMIT: 1700},
        version=1, minor_version=1, source="user", unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}), subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    manager = hass.config_entries.options
    result = await manager.async_init(entry.entry_id)
    with patch.object(hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload) as reload:
        result = await manager.async_configure(
            result["flow_id"], {**MOCK_CONFIG_DATA, key: value},
        )
        assert result["type"] == "form"
        assert result["errors"] == {key: f"invalid_{key}"}
        assert entry.options == {CONF_POWER_LIMIT: 27000, CONF_IDLE_SETPOINT_LIMIT: 1700}
        assert entry.data == MOCK_CONFIG_DATA
        await hass.async_block_till_done()
        reload.assert_not_called()


@pytest.fixture(params=["options", "reconfigure"])
async def pricing_form(flow_hass, request):
    hass, _ = flow_hass
    route = request.param
    entry = ConfigEntry(
        domain=DOMAIN, title="Victron Charge Control", data=MOCK_CONFIG_DATA, options={},
        version=1, minor_version=1, source="user", unique_id=DOMAIN,
        discovery_keys=MappingProxyType({}), subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    manager = hass.config_entries.options if route == "options" else hass.config_entries.flow

    async def open_form():
        if route == "options":
            return await manager.async_init(entry.entry_id)
        return await manager.async_init(DOMAIN, context={"source": route, "entry_id": entry.entry_id})

    return hass, entry, manager, open_form


@pytest.mark.parametrize("field,other,error", WRITABLE_ENTITY_COLLISIONS)
async def test_edit_rejects_duplicate_writable_entities(pricing_form, field, other, error):
    hass, entry, manager, open_form = pricing_form
    form = await open_form()
    invalid = {**CONTROL_ENTITIES, field: CONTROL_ENTITIES[other]}

    with patch.object(hass.config_entries, "async_reload") as reload:
        result = await manager.async_configure(form["flow_id"], invalid)
        await hass.async_block_till_done()

    assert result["type"] == "form"
    assert result["errors"] == {field: error}
    assert entry.data == MOCK_CONFIG_DATA
    assert entry.options == {}
    reload.assert_not_called()


async def test_edit_and_clear_epex_pricing(pricing_form):
    hass, entry, manager, open_form = pricing_form
    hass.states.async_set("sensor.sell_back", "0")
    form = await open_form()
    settings = {**MOCK_CONFIG_DATA, "epex_export_entity": "sensor.sell_back",
                "import_price_formula": "price * 1.21", "export_price_formula": "price - 2"}
    invalid = await manager.async_configure(form["flow_id"], {**settings, "export_price_formula": "round(price)"})
    assert invalid["errors"] == {"export_price_formula": "invalid_price_formula"}
    assert entry.data == MOCK_CONFIG_DATA
    await manager.async_configure(form["flow_id"], settings)
    await hass.async_block_till_done()
    # The coordinator is stubbed in this flow fixture, so its pending replan remains.
    assert entry.data == {**settings, CONF_REPLAN_TARIFFS: True}
    form = await open_form()
    await manager.async_configure(form["flow_id"], dict(MOCK_CONFIG_DATA))
    await hass.async_block_till_done()
    assert entry.data == {**MOCK_CONFIG_DATA, CONF_REPLAN_TARIFFS: True}


@pytest.mark.parametrize("edit_export", [False, True])
async def test_save_stale_form_preserves_concurrent_tariffs(pricing_form, edit_export):
    hass, entry, manager, open_form = pricing_form
    # Earlier versions stored formula text with surrounding whitespace.
    initial = {**MOCK_CONFIG_DATA, CONF_IMPORT_PRICE_FORMULA: " 0 "}
    hass.config_entries.async_update_entry(entry, data=initial)
    form = await open_form()
    current = {**initial, CONF_IMPORT_PRICE_FORMULA: "45"}
    if not edit_export:
        current[CONF_EXPORT_PRICE_FORMULA] = "8"
    hass.config_entries.async_update_entry(entry, data=current)

    hass.states.async_set("sensor.new_soc", "50")
    submitted = {**initial, CONF_BATTERY_SOC_ENTITY: "sensor.new_soc"}
    if edit_export:
        submitted[CONF_EXPORT_PRICE_FORMULA] = "12"
    result = await manager.async_configure(form["flow_id"], submitted)

    assert result["type"] in ("abort", "create_entry")
    expected = {**current, CONF_BATTERY_SOC_ENTITY: "sensor.new_soc"}
    if edit_export:
        expected.update({CONF_EXPORT_PRICE_FORMULA: "12", CONF_REPLAN_TARIFFS: True})
    assert entry.data == expected


async def test_conflicting_clear_after_validation_error_can_be_retried(pricing_form):
    hass, entry, manager, open_form = pricing_form
    initial = {**MOCK_CONFIG_DATA, CONF_IMPORT_PRICE_FORMULA: "25"}
    hass.config_entries.async_update_entry(entry, data=initial)
    form = await open_form()

    # Omitting the import field intentionally clears it.
    invalid = await manager.async_configure(
        form["flow_id"], {**MOCK_CONFIG_DATA, CONF_EXPORT_PRICE_FORMULA: "invalid"},
    )
    assert invalid["errors"] == {CONF_EXPORT_PRICE_FORMULA: "invalid_price_formula"}
    field = next(key for key in invalid["data_schema"].schema if key == CONF_IMPORT_PRICE_FORMULA)
    assert not field.description.get("suggested_value")

    current = {**initial, CONF_IMPORT_PRICE_FORMULA: "45", CONF_EXPORT_PRICE_FORMULA: "8"}
    hass.config_entries.async_update_entry(entry, data=current)
    conflict = await manager.async_configure(form["flow_id"], dict(MOCK_CONFIG_DATA))
    assert conflict["errors"] == {CONF_IMPORT_PRICE_FORMULA: "tariff_changed"}
    assert entry.data == current

    # A second external edit after the warning must be acknowledged too.
    hass.config_entries.async_update_entry(entry, data={**current, CONF_IMPORT_PRICE_FORMULA: "50"})
    conflict = await manager.async_configure(form["flow_id"], dict(MOCK_CONFIG_DATA))
    assert conflict["errors"] == {CONF_IMPORT_PRICE_FORMULA: "tariff_changed"}
    await manager.async_configure(form["flow_id"], dict(MOCK_CONFIG_DATA))
    assert entry.data == {**MOCK_CONFIG_DATA, CONF_EXPORT_PRICE_FORMULA: "8", CONF_REPLAN_TARIFFS: True}


async def test_concurrent_edits_to_same_rate_converge(pricing_form):
    hass, entry, manager, open_form = pricing_form
    form = await open_form()
    current = {**MOCK_CONFIG_DATA, CONF_EXPORT_PRICE_FORMULA: "12"}
    hass.config_entries.async_update_entry(entry, data=current)
    result = await manager.async_configure(form["flow_id"], dict(current))
    assert result["type"] in ("abort", "create_entry")
    assert entry.data == current


class TestConfigFlow:
    """Tests for the initial config flow."""

    @pytest.fixture
    def flow(self):
        """Create a config flow instance with mocked hass."""
        flow = VictronChargeControlConfigFlow()
        flow.hass = MagicMock()
        flow.hass.states.get = MagicMock(return_value=MockState("50"))
        flow.async_set_unique_id = AsyncMock()
        flow._abort_if_unique_id_configured = MagicMock()
        flow.async_create_entry = MagicMock(return_value={"type": "create_entry"})
        flow.async_show_form = MagicMock(return_value={"type": "form"})
        return flow

    @pytest.mark.asyncio
    async def test_show_form_on_no_input(self, flow):
        result = await flow.async_step_entities(user_input=None)
        flow.async_show_form.assert_called_once()
        assert result["type"] == "form"

    @pytest.mark.asyncio
    async def test_create_entry_on_valid_input(self, flow):
        result = await flow.async_step_entities(user_input=dict(MOCK_CONFIG_DATA))
        flow.async_create_entry.assert_called_once_with(
            title="Victron Charge Control",
            data=MOCK_CONFIG_DATA,
        )

    @pytest.mark.asyncio
    async def test_create_entry_with_optional_cost_entities(self, flow):
        await flow.async_step_entities(user_input=dict(MOCK_CONFIG_DATA_WITH_COST))
        flow.async_create_entry.assert_called_once_with(
            title="Victron Charge Control",
            data=MOCK_CONFIG_DATA_WITH_COST,
        )

    @pytest.mark.asyncio
    async def test_create_entry_with_solar_entity(self, flow):
        await flow.async_step_entities(user_input=dict(MOCK_CONFIG_DATA_WITH_SOLAR))
        flow.async_create_entry.assert_called_once_with(
            title="Victron Charge Control",
            data=MOCK_CONFIG_DATA_WITH_SOLAR,
        )

    async def test_grid_consumer_is_optional_power_sensor(self, flow):
        await flow.async_step_entities()
        schema = flow.async_show_form.call_args.kwargs["data_schema"]
        selector = schema.schema[CONF_GRID_CONSUMER_ENTITY]
        assert selector.config["domain"] == ["sensor"]
        assert selector.config["device_class"] == ["power"]
        assert CONF_GRID_CONSUMER_ENTITY not in schema(MOCK_CONFIG_DATA)
        data = {**MOCK_CONFIG_DATA, CONF_GRID_CONSUMER_ENTITY: "sensor.consumer"}
        await flow.async_step_entities(schema(data))
        assert flow.async_create_entry.call_args.kwargs["data"] == data

    async def test_missing_grid_consumer_is_rejected(self, flow):
        flow.hass.states.get.side_effect = (
            lambda entity_id: None if entity_id == "sensor.consumer" else MockState("50")
        )
        await flow.async_step_entities({**MOCK_CONFIG_DATA, CONF_GRID_CONSUMER_ENTITY: "sensor.consumer"})
        assert flow.async_show_form.call_args.kwargs["errors"] == {
            CONF_GRID_CONSUMER_ENTITY: "entity_not_found"
        }

    @pytest.mark.asyncio
    async def test_create_entry_with_dc_feed_in_entity(self, flow):
        await flow.async_step_entities(user_input=dict(MOCK_CONFIG_DATA_WITH_DC_FEED_IN))
        flow.async_create_entry.assert_called_once_with(
            title="Victron Charge Control",
            data=MOCK_CONFIG_DATA_WITH_DC_FEED_IN,
        )

    @pytest.mark.asyncio
    async def test_blank_optional_entities_are_not_stored(self, flow):
        user_input = {
            **MOCK_CONFIG_DATA,
            CONF_GRID_CONSUMPTION_ENTITY: "",
            CONF_GRID_CONSUMER_ENTITY: "",
            CONF_GRID_FEED_IN_ENERGY_ENTITY: "",
            CONF_SOLAR_SURPLUS_ENTITY: "",
            CONF_DC_COUPLED_PV_FEED_IN_ENTITY: "",
        }

        await flow.async_step_entities(user_input=user_input)

        flow.async_create_entry.assert_called_once_with(
            title="Victron Charge Control",
            data=MOCK_CONFIG_DATA,
        )

    @pytest.mark.asyncio
    async def test_error_on_missing_entity(self, flow):
        """Show error if an entity doesn't exist."""

        def side_effect(entity_id):
            if entity_id == "sensor.battery_soc":
                return None  # Entity not found
            return MockState("50")

        flow.hass.states.get = MagicMock(side_effect=side_effect)

        result = await flow.async_step_entities(user_input=dict(MOCK_CONFIG_DATA))

        flow.async_show_form.assert_called_once()
        call_kwargs = flow.async_show_form.call_args
        errors = call_kwargs.kwargs.get("errors") or call_kwargs[1].get("errors", {})
        assert CONF_BATTERY_SOC_ENTITY in errors

    @pytest.mark.asyncio
    async def test_error_on_missing_optional_entity(self, flow):
        """Show error if a configured optional energy entity doesn't exist."""

        def side_effect(entity_id):
            if entity_id == "sensor.grid_consumption_kwh":
                return None
            return MockState("50")

        flow.hass.states.get = MagicMock(side_effect=side_effect)

        await flow.async_step_entities(user_input=dict(MOCK_CONFIG_DATA_WITH_COST))

        flow.async_show_form.assert_called_once()
        call_kwargs = flow.async_show_form.call_args
        errors = call_kwargs.kwargs.get("errors") or call_kwargs[1].get("errors", {})
        assert CONF_GRID_CONSUMPTION_ENTITY in errors

    @pytest.mark.asyncio
    async def test_error_on_missing_dc_feed_in_entity(self, flow):
        """Show error if the configured optional DC feed-in switch doesn't exist."""

        def side_effect(entity_id):
            if entity_id == "switch.dc_pv_feed_in":
                return None
            return MockState("50")

        flow.hass.states.get = MagicMock(side_effect=side_effect)

        await flow.async_step_entities(user_input=dict(MOCK_CONFIG_DATA_WITH_DC_FEED_IN))

        flow.async_show_form.assert_called_once()
        call_kwargs = flow.async_show_form.call_args
        errors = call_kwargs.kwargs.get("errors") or call_kwargs[1].get("errors", {})
        assert CONF_DC_COUPLED_PV_FEED_IN_ENTITY in errors


class TestOptionsFlow:
    """Tests for the options flow."""

    @pytest.fixture
    def options_flow(self):
        """Create an options flow with mocked config entry."""
        config_entry = MagicMock()
        config_entry.data = dict(MOCK_CONFIG_DATA)
        config_entry.options = {}
        flow = VictronChargeControlOptionsFlow(config_entry)
        flow.hass = MagicMock()
        flow.hass.states.get = MagicMock(return_value=MockState("50"))
        flow.hass.config_entries = MagicMock()
        flow.hass.config_entries.async_update_entry = MagicMock()
        flow.async_create_entry = MagicMock(return_value={"type": "create_entry"})
        flow.async_show_form = MagicMock(return_value={"type": "form"})
        return flow

    @pytest.mark.asyncio
    async def test_show_form_on_no_input(self, options_flow):
        result = await options_flow.async_step_init(user_input=None)
        options_flow.async_show_form.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_entry_on_valid_input(self, options_flow):
        new_data = {
            **MOCK_CONFIG_DATA,
            CONF_BATTERY_SOC_ENTITY: "sensor.new_soc",
            CONF_SAFETY_STARTUP_GRACE_SECONDS: DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
        }
        await options_flow.async_step_init(user_input=new_data)
        options_flow.hass.config_entries.async_update_entry.assert_called_once()
        options_flow.async_create_entry.assert_called_once()
        _, kwargs = options_flow.async_create_entry.call_args
        assert kwargs["data"][CONF_SAFETY_STARTUP_GRACE_SECONDS] == DEFAULT_SAFETY_STARTUP_GRACE_SECONDS

    @pytest.mark.asyncio
    async def test_update_entry_with_optional_cost_entities(self, options_flow):
        user_input = {
            **MOCK_CONFIG_DATA_WITH_COST,
            CONF_SAFETY_STARTUP_GRACE_SECONDS: DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
        }
        await options_flow.async_step_init(user_input=user_input)
        options_flow.hass.config_entries.async_update_entry.assert_called_once()
        _, kwargs = options_flow.hass.config_entries.async_update_entry.call_args
        assert kwargs["data"][CONF_GRID_CONSUMPTION_ENTITY] == "sensor.grid_consumption_kwh"
        assert kwargs["data"][CONF_GRID_FEED_IN_ENERGY_ENTITY] == "sensor.grid_feed_in_kwh"

    @pytest.mark.asyncio
    async def test_update_entry_with_solar_entity(self, options_flow):
        user_input = {
            **MOCK_CONFIG_DATA_WITH_SOLAR,
            CONF_SAFETY_STARTUP_GRACE_SECONDS: DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
        }
        await options_flow.async_step_init(user_input=user_input)
        _, kwargs = options_flow.hass.config_entries.async_update_entry.call_args
        assert kwargs["data"][CONF_SOLAR_SURPLUS_ENTITY] == "sensor.solar_surplus"

    @pytest.mark.asyncio
    async def test_update_entry_with_dc_feed_in_entity(self, options_flow):
        user_input = {
            **MOCK_CONFIG_DATA_WITH_DC_FEED_IN,
            CONF_SAFETY_STARTUP_GRACE_SECONDS: DEFAULT_SAFETY_STARTUP_GRACE_SECONDS,
        }
        await options_flow.async_step_init(user_input=user_input)
        _, kwargs = options_flow.hass.config_entries.async_update_entry.call_args
        assert kwargs["data"][CONF_DC_COUPLED_PV_FEED_IN_ENTITY] == "switch.dc_pv_feed_in"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("optional_key", OPTIONAL_ENTITY_KEYS)
    @pytest.mark.parametrize("blank", ["", None])
    async def test_clears_blank_optional_entity(self, options_flow, optional_key, blank):
        options_flow._config_entry.data = {**MOCK_CONFIG_DATA, optional_key: "sensor.old"}

        await options_flow.async_step_init({**MOCK_CONFIG_DATA, optional_key: blank})

        saved = options_flow.hass.config_entries.async_update_entry.call_args.kwargs["data"]
        expected = dict(MOCK_CONFIG_DATA)
        if optional_key == CONF_EPEX_EXPORT_ENTITY:
            expected[CONF_REPLAN_TARIFFS] = True
        assert saved == expected

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "removed_keys", [(key,) for key in OPTIONAL_ENTITY_KEYS] + [OPTIONAL_ENTITY_KEYS]
    )
    async def test_cleared_selectors_stay_empty_after_reopening(
        self, options_flow, removed_keys
    ):
        configured = {
            **MOCK_CONFIG_DATA_WITH_COST,
            "gx_minimum_soc_entity": "number.gx_minimum_soc",
            **MOCK_CONFIG_DATA_WITH_SOLAR,
            **MOCK_CONFIG_DATA_WITH_DC_FEED_IN,
            CONF_GRID_CONSUMER_ENTITY: "sensor.consumer",
            "max_discharge_power_entity": "number.max_discharge_power",
            CONF_BATTERY_POWER_ENTITY: "sensor.battery_power",
            CONF_GRID_POWER_ENTITY: "sensor.site_grid",
            "epex_export_entity": "sensor.epex_export",
        }
        options_flow.hass.states.get.side_effect = lambda entity: (
            MockState("20", {"unit_of_measurement": "%"}) if entity == "number.gx_minimum_soc"
            else MockState("50", {"device_class": "power", "unit_of_measurement": "W"})
        )
        options_flow._config_entry.data = {**configured, "unrelated_setting": "preserved"}
        await options_flow.async_step_init()
        schema = options_flow.async_show_form.call_args.kwargs["data_schema"]
        for key in schema.schema:
            if key in OPTIONAL_ENTITY_KEYS:
                assert key.description["suggested_value"] == configured[key]

        submitted = {
            key: value for key, value in configured.items() if key not in removed_keys
        }
        submitted[CONF_BATTERY_SOC_ENTITY] = "sensor.new_soc"
        submitted[CONF_SAFETY_STARTUP_GRACE_SECONDS] = 45
        validated = schema(submitted)
        assert all(key not in validated for key in removed_keys)
        await options_flow.async_step_init(validated)

        saved = options_flow.hass.config_entries.async_update_entry.call_args.kwargs["data"]
        expected = {
            key: value
            for key, value in submitted.items()
            if key not in (CONF_SAFETY_STARTUP_GRACE_SECONDS, CONF_USE_SOLCAST_FORECAST)
        }
        if CONF_EPEX_EXPORT_ENTITY in removed_keys:
            expected[CONF_REPLAN_TARIFFS] = True
        assert saved == {**expected, "unrelated_setting": "preserved"}
        assert options_flow.async_create_entry.call_args.kwargs["data"] == {
            CONF_POWER_LIMIT: DEFAULT_POWER_LIMIT,
            CONF_IDLE_SETPOINT_LIMIT: DEFAULT_IDLE_SETPOINT_LIMIT,
            CONF_SAFETY_STARTUP_GRACE_SECONDS: 45,
            CONF_USE_SOLCAST_FORECAST: True,
        }

        options_flow._config_entry.data = saved
        await options_flow.async_step_init()
        reopened_schema = options_flow.async_show_form.call_args.kwargs["data_schema"]
        for key in reopened_schema.schema:
            if key in removed_keys:
                assert not key.description.get("suggested_value")
        assert all(key not in reopened_schema(submitted) for key in removed_keys)

    @pytest.mark.asyncio
    async def test_save_with_unconfigured_optional_entities(self, options_flow):
        await options_flow.async_step_init()
        schema = options_flow.async_show_form.call_args.kwargs["data_schema"]
        submitted = {**MOCK_CONFIG_DATA, CONF_BATTERY_SOC_ENTITY: "sensor.new_soc"}

        await options_flow.async_step_init(schema(submitted))

        saved = options_flow.hass.config_entries.async_update_entry.call_args.kwargs["data"]
        assert saved == submitted

    @pytest.mark.asyncio
    @pytest.mark.parametrize("enabled", [True, False])
    async def test_forecast_option_preserves_entities_and_other_options(self, options_flow, enabled):
        options_flow._config_entry.options = {
            CONF_SAFETY_STARTUP_GRACE_SECONDS: 45,
            "unrelated_option": "preserved",
        }
        await options_flow.async_step_init({**MOCK_CONFIG_DATA, CONF_USE_SOLCAST_FORECAST: enabled})

        assert options_flow.hass.config_entries.async_update_entry.call_args.kwargs["data"] == MOCK_CONFIG_DATA
        assert options_flow.async_create_entry.call_args.kwargs["data"] == {
            CONF_POWER_LIMIT: DEFAULT_POWER_LIMIT,
            CONF_IDLE_SETPOINT_LIMIT: DEFAULT_IDLE_SETPOINT_LIMIT,
            CONF_SAFETY_STARTUP_GRACE_SECONDS: 45,
            CONF_USE_SOLCAST_FORECAST: enabled,
            "unrelated_option": "preserved",
        }

    @pytest.mark.asyncio
    async def test_forecast_defaults_and_validation_redisplay(self, options_flow):
        await options_flow.async_step_init()
        schema = options_flow.async_show_form.call_args.kwargs["data_schema"]
        assert schema(MOCK_CONFIG_DATA)[CONF_USE_SOLCAST_FORECAST] is True
        options_flow.hass.states.get.return_value = None
        await options_flow.async_step_init({**MOCK_CONFIG_DATA, CONF_USE_SOLCAST_FORECAST: False})
        schema = options_flow.async_show_form.call_args.kwargs["data_schema"]
        assert schema(MOCK_CONFIG_DATA)[CONF_USE_SOLCAST_FORECAST] is False

    @pytest.mark.parametrize("power,idle", [(1, 0), (1201, 7), (15000, 500), (27000, 1250), (1000000, 1000001)])
    async def test_power_limit_options(self, options_flow, power, idle):
        options_flow._config_entry.options = {
            CONF_POWER_LIMIT: power, CONF_IDLE_SETPOINT_LIMIT: idle,
            "unrelated_option": "preserved",
        }
        await options_flow.async_step_init()
        schema = options_flow.async_show_form.call_args.kwargs["data_schema"]
        prefilled = schema(MOCK_CONFIG_DATA)
        assert prefilled[CONF_POWER_LIMIT] == power
        assert prefilled[CONF_IDLE_SETPOINT_LIMIT] == idle
        for key in (CONF_POWER_LIMIT, CONF_IDLE_SETPOINT_LIMIT):
            assert schema.schema[key].config["step"] == 1
            assert schema.schema[key].config.get("max") is None

        await options_flow.async_step_init(prefilled)
        saved = options_flow.hass.config_entries.async_update_entry.call_args.kwargs
        assert saved["data"] == MOCK_CONFIG_DATA
        assert saved["options"][CONF_POWER_LIMIT] == power
        assert saved["options"][CONF_IDLE_SETPOINT_LIMIT] == idle
        assert saved["options"]["unrelated_option"] == "preserved"
        options_flow.hass.config_entries.async_schedule_reload.assert_called_once()

    async def test_power_limit_defaults_and_error_redisplay(self, options_flow):
        await options_flow.async_step_init()
        schema = options_flow.async_show_form.call_args.kwargs["data_schema"]
        assert schema(MOCK_CONFIG_DATA)[CONF_POWER_LIMIT] == DEFAULT_POWER_LIMIT
        assert schema(MOCK_CONFIG_DATA)[CONF_IDLE_SETPOINT_LIMIT] == DEFAULT_IDLE_SETPOINT_LIMIT
        options_flow.hass.states.get.return_value = None
        await options_flow.async_step_init({
            **MOCK_CONFIG_DATA, CONF_POWER_LIMIT: 27000, CONF_IDLE_SETPOINT_LIMIT: 1250,
        })
        schema = options_flow.async_show_form.call_args.kwargs["data_schema"]
        assert schema(MOCK_CONFIG_DATA)[CONF_POWER_LIMIT] == 27000
        assert schema(MOCK_CONFIG_DATA)[CONF_IDLE_SETPOINT_LIMIT] == 1250
        options_flow.hass.config_entries.async_update_entry.assert_not_called()
        options_flow.hass.config_entries.async_schedule_reload.assert_not_called()

    @pytest.mark.parametrize("key", [CONF_POWER_LIMIT, CONF_IDLE_SETPOINT_LIMIT])
    @pytest.mark.parametrize("value", [-1, 1.5, "nan", "inf", "-inf", "bad", None, True])
    async def test_invalid_power_limit(self, options_flow, key, value):
        await options_flow.async_step_init({**MOCK_CONFIG_DATA, key: value})
        form = options_flow.async_show_form.call_args.kwargs
        assert form["errors"] == {key: f"invalid_{key}"}
        field = next(field for field in form["data_schema"].schema if field == key)
        assert field.default() == value
        options_flow.hass.config_entries.async_update_entry.assert_not_called()
        options_flow.hass.config_entries.async_schedule_reload.assert_not_called()
        options_flow.async_create_entry.assert_not_called()

    async def test_zero_power_limit_rejected(self, options_flow):
        await options_flow.async_step_init({**MOCK_CONFIG_DATA, CONF_POWER_LIMIT: 0})
        assert options_flow.async_show_form.call_args.kwargs["errors"] == {
            CONF_POWER_LIMIT: "invalid_power_limit",
        }
        options_flow.hass.config_entries.async_update_entry.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "invalid_key", [CONF_BATTERY_SOC_ENTITY, CONF_SOLAR_SURPLUS_ENTITY]
    )
    async def test_validation_error_preserves_cleared_selection(
        self, options_flow, invalid_key
    ):
        options_flow._config_entry.data = dict(MOCK_CONFIG_DATA_WITH_COST)
        submitted = {**MOCK_CONFIG_DATA, invalid_key: "sensor.missing"}
        options_flow.hass.states.get.side_effect = (
            lambda entity_id: None if entity_id == "sensor.missing" else MockState("50")
        )

        await options_flow.async_step_init(submitted)

        options_flow.hass.config_entries.async_update_entry.assert_not_called()
        options_flow.async_create_entry.assert_not_called()
        form = options_flow.async_show_form.call_args.kwargs
        assert form["errors"] == {invalid_key: "entity_not_found"}
        for key in form["data_schema"].schema:
            if key in (CONF_GRID_CONSUMPTION_ENTITY, CONF_GRID_FEED_IN_ENERGY_ENTITY):
                assert not key.description.get("suggested_value")
        validated = form["data_schema"](submitted)
        assert CONF_GRID_CONSUMPTION_ENTITY not in validated
        assert CONF_GRID_FEED_IN_ENERGY_ENTITY not in validated

    @pytest.mark.asyncio
    async def test_grace_period_value_is_persisted_to_options(self, options_flow):
        """User-chosen grace period lands in entry.options (not entry.data)."""
        user_input = {
            **MOCK_CONFIG_DATA,
            CONF_SAFETY_STARTUP_GRACE_SECONDS: 45,
        }

        await options_flow.async_step_init(user_input=user_input)

        # The grace period must be in options (the create_entry return value),
        # never in data (the entity reference store).
        _, update_kwargs = options_flow.hass.config_entries.async_update_entry.call_args
        assert CONF_SAFETY_STARTUP_GRACE_SECONDS not in update_kwargs["data"]
        _, create_kwargs = options_flow.async_create_entry.call_args
        assert create_kwargs["data"][CONF_SAFETY_STARTUP_GRACE_SECONDS] == 45

    @pytest.mark.asyncio
    async def test_error_on_missing_entity(self, options_flow):
        def side_effect(entity_id):
            if entity_id == "sensor.battery_soc":
                return None
            return MockState("50")

        options_flow.hass.states.get = MagicMock(side_effect=side_effect)

        await options_flow.async_step_init(user_input=dict(MOCK_CONFIG_DATA))

        options_flow.async_show_form.assert_called_once()
        call_kwargs = options_flow.async_show_form.call_args
        errors = call_kwargs.kwargs.get("errors") or call_kwargs[1].get("errors", {})
        assert CONF_BATTERY_SOC_ENTITY in errors


async def test_manual_gx_setup_defaults_to_token_pairing(flow_hass):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    menu = await manager.async_init(DOMAIN, context={"source": "user"})
    assert menu["menu_options"] == ["connect", "entities"]
    form = await manager.async_configure(menu["flow_id"], {"next_step_id": "connect"})
    assert form["data_schema"]({"host": "gx.local"}) == {"host": "gx.local", "security": "pair"}
