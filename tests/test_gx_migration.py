"""Upgrade an existing HA controller through Repairs, with real GX broker traffic."""

import pytest
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import eventually, traffic

from .conftest import MOCK_CONFIG_DATA
from .test_gx_actions import MODE, OPTIMIZED, set_mode, status
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry
from .test_gx_replay import HOLD, writes as writes
from .test_tariffs import BUY, priced_actions, publish_intervals, set_tariff


@pytest.fixture
def patch_store():
    """Load real Home Assistant schedule stores."""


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


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: 0}}], indirect=True)
@pytest.mark.parametrize("owned", [True, False])
async def test_old_discharge_marker_needs_review_before_any_cleanup(controller_hass, gx, writes, owned):
    hass = controller_hass
    entry = await upgrade(hass, gx)
    plan = Store(hass, 2, f"{DOMAIN}_schedule.{entry.entry_id}")
    legacy = "number.not_a_proof_of_ram_ownership"
    await plan.async_save({"discharge_release_entity": legacy})
    assert await hass.config_entries.async_reload(entry.entry_id)
    issue_id = f"gx_migration_{entry.entry_id}"
    repair = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert repair.translation_placeholders["entity"] == legacy
    await bind(hass, gx, entry)
    assert entry.data.get("migration_pending")
    assert await hass.config_entries.async_reload(entry.entry_id)
    manager = repairs_flow_manager(hass)
    form = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    assert form["description_placeholders"]["entity"] == legacy
    assert form["description_placeholders"]["installation"] == "aabbccddeeff"
    assert gx.password not in str(form)
    form = await manager.async_configure(form["flow_id"], {})
    assert form["errors"]
    assert (await plan.async_load())["discharge_release_entity"] == legacy
    assert writes == []
    result = await manager.async_configure(form["flow_id"], (
        {"installation": True, "ram": True, "owed": True} if owned else {"resolved": True}
    ))
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert not entry.data.get("migration_pending")
    if owned:
        await eventually(lambda: not entry.runtime_data.control.cleanup)
    assert (await status(hass))["mode"] == "off"
    assert writes == ([(HOLD, -1)] if owned else [])
    assert not (await plan.async_load())["discharge_release_entity"]


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize("plan", ["empty", "edited", "fixed", "tariff"])
async def test_resume_auto_preserves_intervals_until_replan(controller_hass, gx, plan):
    hass = controller_hass
    entry = await upgrade(hass, gx)
    publish_intervals(hass)
    await eventually(lambda: priced_actions(hass) == ["idle", "idle"])
    await hass.services.async_call(DOMAIN, "clear_schedule", {}, blocking=True)
    expected = ["idle", "idle"]
    if plan == "edited":
        start = hass.states.get("sensor.epex_spot").attributes["data"][1]["start_time"]
        await hass.services.async_call(DOMAIN, "set_slot_action", {
            "start_time": start, "action": "charge",
        }, blocking=True)
        expected = ["idle", "charge"]
    if plan == "fixed":
        await hass.services.async_call(DOMAIN, "set_fixed_plan_hour", {
            "plan": 1, "hour": 11, "action": "pv_charge",
        }, blocking=True)
        await hass.services.async_call("select", "select_option", {
            "entity_id": "select.victron_charge_control_active_fixed_plan", "option": "1",
        }, blocking=True)
        expected = ["idle", "pv_charge"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await bind(hass, gx, entry)
    await eventually(lambda: priced_actions(hass) == expected)
    manager = repairs_flow_manager(hass)
    issue_id = f"gx_resume_{entry.entry_id}"
    form = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    if plan == "tariff":
        await set_tariff(hass, BUY, "price - 10")
        expected = ["charge", "charge"]
    result = await manager.async_configure(form["flow_id"], {"resume": True})
    assert result["type"] == "create_entry"
    assert (await status(hass))["mode"] == "auto"
    await eventually(lambda: priced_actions(hass) == expected)
    await set_mode(hass, "off")
    await eventually(lambda: not entry.runtime_data.control.cleanup)
    await set_mode(hass, "auto")
    await eventually(lambda: priced_actions(hass) == ["charge", expected[1] if plan != "edited" else "idle"])


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: None}}], indirect=True)
async def test_null_hold_cannot_authorize_old_release(controller_hass, gx, writes):
    hass = controller_hass
    entry = await upgrade(hass, gx)
    plan = Store(hass, 2, f"{DOMAIN}_schedule.{entry.entry_id}")
    legacy = "number.hub4_max_discharge_power"
    await plan.async_save({"discharge_release_entity": legacy})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await bind(hass, gx, entry)
    manager = repairs_flow_manager(hass)
    form = await manager.async_init(DOMAIN, context={"issue_id": f"gx_migration_{entry.entry_id}"})
    retry = await manager.async_configure(form["flow_id"], {
        "installation": True, "ram": True, "owed": True,
    })
    assert retry["errors"] == {"base": "verification_failed"}
    assert (await plan.async_load())["discharge_release_entity"] == legacy
    with pytest.raises(ServiceValidationError):
        await set_mode(hass, "auto")
    assert writes == []


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_resume_cannot_override_a_new_choice(controller_hass, gx):
    hass = controller_hass
    entry = await upgrade(hass, gx, mode="force_discharge")
    await bind(hass, gx, entry)
    manager = repairs_flow_manager(hass)
    form = await manager.async_init(DOMAIN, context={"issue_id": f"gx_resume_{entry.entry_id}"})
    form = await manager.async_configure(form["flow_id"], {"resume": True})
    await set_mode(hass, "manual")
    await set_mode(hass, "off")
    result = await manager.async_configure(form["flow_id"], {"confirm": True})
    assert result["type"] == "abort"
    assert (await status(hass))["mode"] == "off"
