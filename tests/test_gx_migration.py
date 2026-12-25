"""Upgrade an existing HA controller through Repairs, with real GX broker traffic."""

import pytest
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import eventually, traffic

from .conftest import MOCK_CONFIG_DATA
from .test_gx_actions import MODE, OPTIMIZED, set_mode, status
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry


async def upgrade(hass, gx, *, mode="auto", version=2):
    """Reuse an existing HA device and its RestoreEntity data as a v2 installation."""
    assert await async_setup_component(hass, "repairs", {})
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    entry = gx_entry(gx, binding={"settings": "0", "hub4": "0"}, epex_spot_entity="sensor.epex_spot")
    await hass.config_entries.async_add(entry)
    assert entry.state is ConfigEntryState.LOADED
    original = er.async_get(hass).async_get(MODE)
    hass.states.async_set(MODE, mode)
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(
        entry, minor_version=version, data=dict(MOCK_CONFIG_DATA),
        options={"buy_price": "7", "other": 12} if version == 1 else {"other": 12},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert er.async_get(hass).async_get(MODE).device_id == original.device_id
    return entry


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize("version", [1, 2])
async def test_upgrade_restores_off_and_keeps_repair_across_cancel_and_restart(controller_hass, gx, version):
    hass = controller_hass
    entry = await upgrade(hass, gx, version=version)
    assert entry.minor_version == 3
    assert entry.options == {"other": 12}
    if version == 1:
        assert entry.data["import_price_formula"] == "7"
    for _ in range(2):
        assert entry.data["migration_pending"] and entry.data["previous_mode"] == "auto"
        assert hass.states.is_state(MODE, "off")
        assert (await status(hass))["mode"] == "off"
        with pytest.raises(ServiceValidationError):
            await set_mode(hass, "force_charge")
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call("select", "select_option", {
                "entity_id": MODE, "option": "manual",
            }, blocking=True)
        repair = ir.async_get(hass).async_get_issue(DOMAIN, f"gx_migration_{entry.entry_id}")
        assert repair and repair.is_fixable
        manager = repairs_flow_manager(hass)
        form = await manager.async_init(DOMAIN, context={"issue_id": repair.issue_id})
        assert form["description_placeholders"]["mode"] == "auto"
        manager.async_abort(form["flow_id"])
        assert await hass.config_entries.async_reload(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_repair_hands_off_to_entry_wizard_without_closing_issue(controller_hass, gx):
    hass = controller_hass
    entry = await upgrade(hass, gx)
    manager = repairs_flow_manager(hass)
    issue_id = f"gx_migration_{entry.entry_id}"
    form = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    result = await manager.async_configure(form["flow_id"], {})
    kind, flow_id = result["next_flow"]
    assert kind == "config_flow"
    flow = hass.config_entries.flow.async_get(flow_id)
    assert flow["context"]["entry_id"] == entry.entry_id
    assert flow["context"]["source"] == "reconfigure"
    hass.config_entries.flow.async_abort(flow_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert (await status(hass))["mode"] == "off"
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def bind(hass, gx, entry):
    from custom_components.victron_charge_control.migration import async_bind_entry

    data = gx_entry(gx, binding={"settings": "0", "hub4": "0"}, epex_spot_entity="sensor.epex_spot").data
    assert await async_bind_entry(hass, entry, {**entry.data, **data}, entry.options)
    await hass.async_block_till_done()


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_migration_finishes_off_and_requires_deliberate_force_confirmation(controller_hass, gx):
    hass = controller_hass
    entry = await upgrade(hass, gx, mode="force_charge")
    await bind(hass, gx, entry)
    assert not entry.data.get("migration_pending")
    assert "grid_setpoint_entity" not in entry.data
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"gx_migration_{entry.entry_id}")
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass.states.is_state(MODE, "off")
    manager = repairs_flow_manager(hass)
    issue_id = f"gx_resume_{entry.entry_id}"
    form = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    assert form["description_placeholders"]["mode"] == "force_charge"
    form = await manager.async_configure(form["flow_id"], {"resume": True})
    assert form["step_id"] == "confirm_force"
    assert (await status(hass))["mode"] == "off"
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    result = await manager.async_configure(form["flow_id"], {"confirm": True})
    assert result["type"] == "create_entry"
    assert (await status(hass))["mode"] == "force_charge"
    assert "previous_mode" not in entry.data
    assert not ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 3000)
    assert hass.states.is_state(MODE, "force_charge")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await eventually(lambda: entry.runtime_data.control.mode == "force_charge")
