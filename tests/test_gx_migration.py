"""Upgrade an existing HA controller through Repairs, with real GX broker traffic."""

import json
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.components.websocket_api import ActiveConnection
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.config_entries import ConfigEntryState, ConfigEntryStore
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.setup import async_setup_component

from custom_components.victron_charge_control.const import DOMAIN, STORAGE_KEY_PREFIX
from dev.gx.lab import simulator
from dev.gx.tests.test_protocol import eventually, traffic

from .conftest import MOCK_CONFIG_DATA
from .test_gx_actions import MODE, OPTIMIZED, reject_operator_script, set_mode, status
from .test_gx_diagnostics import websocket_status
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry, connect_gx, finish_review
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
    unavailable = await manager.async_init(DOMAIN, context={"issue_id": repair.issue_id})
    assert unavailable["reason"] == "unavailable"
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


async def migration_review(hass, gx, entry):
    manager = repairs_flow_manager(hass)
    form = await manager.async_init(DOMAIN, context={"issue_id": f"gx_migration_{entry.entry_id}"})
    result = await manager.async_configure(form["flow_id"], {})
    kind, flow_id = result["next_flow"]
    assert kind == "config_flow"
    review = await connect_gx(hass, gx, flow_id)
    assert review["step_id"] == "review"
    return review


async def bind(hass, gx, entry, *, failure=False, choices=None):
    review = await migration_review(hass, gx, entry)
    result = await finish_review(hass, review["flow_id"], choices)
    assert (result["reason"] == "migration_failed") is failure
    await hass.async_block_till_done()


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_migration_shows_choices_and_keeps_fixed_targets(controller_hass, gx, writes):
    hass = controller_hass
    entry = await upgrade(hass, gx, mode="off")
    offsets = {"soc_recovery_offset": 4, "soc_recovery_target_offset": 0}
    hass.config_entries.async_update_entry(entry, data={**entry.data, **offsets})
    review = await migration_review(hass, gx, entry)
    fields = review["data_schema"].schema
    assert not {"settings", "hub4", "recovery"}.intersection(fields)
    assert "meter" in fields
    assert "Settings 0" in review["description_placeholders"]["services"]
    assert "RAM override 0" in review["description_placeholders"]["services"]
    manager = hass.config_entries.flow
    flow_id = review["flow_id"]
    prices = await manager.async_configure(flow_id, {"meter": "none"})
    assert prices["step_id"] == "prices"
    inputs = await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
    assert inputs["step_id"] == "inputs"
    assert not offsets.keys() & inputs["data_schema"].schema.keys()
    translations = await async_get_translations(hass, "en", "config", [DOMAIN])
    for form, detail in ((review, "Slot 0 day"), (prices, "ct/kWh"), (inputs, "Grid Consumer")):
        template = translations[f"component.{DOMAIN}.config.step.{form['step_id']}.description"]
        assert "<" not in template
        description = template.format_map(form["description_placeholders"])
        visible, details = description.split("<details><summary>")
        assert detail not in visible and detail in details.split("</summary>")[1]
        assert details.endswith("</details>")
        if form is review:
            assert "Setup blockers" in visible and "ESS checks" in visible
    confirm = await manager.async_configure(flow_id, {})
    assert confirm["step_id"] == "confirm"
    summary = confirm["description_placeholders"]
    assert "RAM override 0" in summary["services"]
    assert "Slot 0 day" not in str(summary)
    description = translations[f"component.{DOMAIN}.config.step.confirm.description"].format_map(summary)
    assert "Saved v2 mode" not in description
    assert "Repairs" in description and "discharge override" in description
    assert (await manager.async_configure(flow_id, {}))["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data["binding"] == {
        "settings": "0", "hub4": "0", "meter": "none", "grid_source": "phases",
        "phase_count": "3", "recovery": False,
    }
    assert {key: entry.data[key] for key in offsets} == offsets
    assert hass.states.is_state(MODE, "off")
    assert writes == []


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_migration_meter_retry_keeps_recovery_unchecked(controller_hass, gx):
    hass = controller_hass
    entry = await upgrade(hass, gx, mode="off")
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "gx_minimum_soc_entity": "number.minimum"}
    )
    review = await migration_review(hass, gx, entry)
    assert review["data_schema"]({})["recovery"] is True
    manager = hass.config_entries.flow
    flow_id = review["flow_id"]
    retry = await manager.async_configure(flow_id, {
        "grid_source": "meter", "meter": "none", "recovery": False,
    })
    assert retry["errors"] == {"meter": "gx_meter_missing"}
    assert retry["data_schema"]({})["recovery"] is False
    assert (await manager.async_configure(flow_id, {"meter": "30"}))["step_id"] == "prices"
    manager.async_abort(flow_id)
    assert entry.data["migration_pending"]
    assert hass.states.is_state(MODE, "off")
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_migration_finishes_off_and_requires_deliberate_force_confirmation(controller_hass, gx):
    hass = controller_hass
    entry = await upgrade(hass, gx, mode="force_charge")
    flow_id = (await migration_review(hass, gx, entry))["flow_id"]
    wizard = hass.config_entries.flow
    await wizard.async_configure(flow_id, {})
    await wizard.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
    confirm = await wizard.async_configure(flow_id, {})
    translations = await async_get_translations(hass, "en", "config", [DOMAIN])
    template = translations[f"component.{DOMAIN}.config.step.confirm.description"]
    description = template.format_map(confirm["description_placeholders"])
    assert "Control mode** · **Off" in description
    assert "Saved v2 mode" in description and "Force Charge" in description
    assert "Repairs" in description and "extra confirmation" in description
    wizard.async_abort(flow_id)
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass.states.is_state(MODE, "off")
    assert entry.data["previous_mode"] == "force_charge"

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


async def review_old_override(hass, gx, *, choices=None):
    """Restart mid-migration, then reopen the saved discharge evidence."""
    entry = await upgrade(hass, gx)
    plan = Store(hass, 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    legacy = "number.not_a_proof_of_ram_ownership"
    await plan.async_save({"discharge_release_entity": legacy})
    assert await hass.config_entries.async_reload(entry.entry_id)
    issue_id = f"gx_migration_{entry.entry_id}"
    repair = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert repair.translation_placeholders["entity"] == legacy
    await bind(hass, gx, entry, choices=choices)
    assert entry.data.get("migration_pending")
    assert await hass.config_entries.async_reload(entry.entry_id)
    manager = repairs_flow_manager(hass)
    form = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    return entry, plan, legacy, manager, form


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_old_review_cannot_clear_a_different_restored_override(controller_hass, gx, writes):
    hass = controller_hass
    entry, plan, legacy, manager, form = await review_old_override(hass, gx)
    assert form["description_placeholders"]["entity"] == legacy

    async def assert_review_rejected(expected_entity):
        retry = await manager.async_configure(form["flow_id"], {"resolved": True})
        assert retry["errors"] == {"base": "verification_failed"}
        assert (await plan.async_load())["discharge_release_entity"] == expected_entity

    # Firmware can change after the wizard inspected the GX.
    await gx.control(firmware="v3.49")
    await assert_review_rejected(legacy)
    await gx.control(firmware="v3.85")

    assert await hass.config_entries.async_unload(entry.entry_id)
    await assert_review_rejected(legacy)

    # A backup restored while the form was open refers to a different actuator.
    replacement = "number.other_old_override"
    await plan.async_save({"discharge_release_entity": replacement})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await assert_review_rejected(replacement)
    assert entry.data["migration_pending"]
    assert hass.states.is_state(MODE, "off")
    assert writes == []


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_removed_price_source_reopens_setup_before_resolving_override(controller_hass, gx, writes):
    hass = controller_hass
    entry, plan, legacy, manager, form = await review_old_override(hass, gx)
    hass.states.async_remove("sensor.epex_spot")
    result = await manager.async_configure(form["flow_id"], {"resolved": True})
    assert entry.data["migration_pending"]
    assert (await plan.async_load())["discharge_release_entity"] == legacy
    assert result["next_flow"][0] == "config_flow"
    hass.config_entries.flow.async_abort(result["next_flow"][1])
    assert writes == []


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: 0}}], indirect=True)
@pytest.mark.parametrize("owned", [True, False])
async def test_old_discharge_marker_needs_review_before_any_cleanup(controller_hass, gx, writes, owned):
    hass = controller_hass
    entry, plan, legacy, manager, form = await review_old_override(hass, gx)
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
    entry, plan, legacy, manager, form = await review_old_override(hass, gx)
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
    user = await hass.auth.async_create_user("Operator")
    await hass.services.async_call(
        DOMAIN, "set_gx_mode", {"mode": "manual"}, blocking=True, context=Context(user_id=user.id),
    )
    await set_mode(hass, "off")
    result = await manager.async_configure(form["flow_id"], {"confirm": True})
    assert result["type"] == "abort"
    assert (await status(hass))["mode"] == "off"


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_resume_rechecks_entry_and_soc_when_submitted(controller_hass, gx, writes):
    hass = controller_hass
    entry = await upgrade(hass, gx)
    await bind(hass, gx, entry)
    manager = repairs_flow_manager(hass)
    context = {"issue_id": f"gx_resume_{entry.entry_id}"}
    for fault in ("reload", "missing_soc"):
        form = await manager.async_init(DOMAIN, context=context)
        assert form["description_placeholders"]["mode"] == "auto"
        if fault == "reload":
            assert await hass.config_entries.async_reload(entry.entry_id)
        else:
            await gx.control(lost_soc=True)
            await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_soc", "unavailable"))
        result = await manager.async_configure(form["flow_id"], {"resume": True})
        assert result["reason"] == "unavailable"
        assert hass.states.is_state(MODE, "off")
        assert (await status(hass))["resume_mode"] == "auto"
        assert writes == []


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_stay_off_rejects_automations_until_user_selects_auto(controller_hass, gx, writes):
    hass = controller_hass
    entry = await upgrade(hass, gx)
    publish_intervals(hass)
    await bind(hass, gx, entry)
    manager = repairs_flow_manager(hass)
    issue_id = f"gx_resume_{entry.entry_id}"
    form = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    result = await manager.async_configure(form["flow_id"], {"resume": False})
    assert result["type"] == "create_entry"
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert not ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    payload = websocket_status(hass)["result"]
    assert payload["resume_mode"] is None
    assert payload["requires_manual_activation"] is True
    await set_mode(hass, "off")
    with pytest.raises(ServiceValidationError):
        await set_mode(hass, "force_discharge")
    user = await hass.auth.async_create_user("Operator")
    select_auto = {"entity_id": MODE, "option": "auto"}
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "select", "select_option", select_auto, blocking=True,
            context=Context(user_id=user.id, parent_id="automation"),
        )
    assert writes == []
    await hass.services.async_call(
        "select", "select_option", select_auto, blocking=True, context=Context(user_id=user.id),
    )
    await eventually(lambda: priced_actions(hass) == ["charge", "idle"])
    assert (await status(hass))["mode"] == "auto"
    await set_mode(hass, "off")
    payload = websocket_status(hass)["result"]
    assert payload["mode"] == "off"
    assert payload["requires_manual_activation"] is False


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_failed_mapping_readback_stays_off_through_websocket_and_shutdown(controller_hass, gx, writes):
    hass = controller_hass
    entry = await upgrade(hass, gx)
    with patch.object(ConfigEntryStore, "async_load", side_effect=OSError("I/O failure")):
        await bind(hass, gx, entry, failure=True)
    assert entry.data.get("migration_pending")
    assert entry.data["grid_setpoint_entity"] == "number.grid_setpoint"
    assert await hass.config_entries.async_reload(entry.entry_id)
    user = await hass.auth.async_create_user("Operator")
    replies = []
    connection = ActiveConnection(MagicMock(), hass, replies.append, user, None, None)
    connection.async_handle({
        "id": 1, "type": "call_service", "domain": DOMAIN,
        "service": "set_gx_mode", "service_data": {"mode": "force_charge"},
    })
    await eventually(lambda: replies)
    response = replies[0] if isinstance(replies[0], dict) else json.loads(replies[0])
    assert not response["success"]
    assert "migration" in response["error"]["message"]
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert not hass.services.has_service(DOMAIN, "set_gx_mode")
    assert writes == []


async def test_missing_recovery_minimum_reopens_setup_before_resolving_override(controller_hass):
    hass = controller_hass
    reports = [("settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit", 15)]
    async with simulator(reports=OPTIMIZED, sync_reports=reports) as gx:
        entry, plan, legacy, manager, form = await review_old_override(hass, gx, choices={"recovery": True})
        reports.clear()
        result = await manager.async_configure(form["flow_id"], {"resolved": True})
        assert entry.data["migration_pending"]
        assert (await plan.async_load())["discharge_release_entity"] == legacy
        assert result["next_flow"][0] == "config_flow"
        hass.config_entries.flow.async_abort(result["next_flow"][1])
        assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_resume_action_is_direct_one_time_and_confirms_force(controller_hass, gx, writes):
    hass = controller_hass
    entry = await upgrade(hass, gx, mode="force_charge")
    user = await hass.auth.async_create_user("Operator")
    operator = Context(user_id=user.id)

    async def resume(context, mode="force_charge", confirm=True):
        await hass.services.async_call(
            DOMAIN, "resume_gx_mode", {"mode": mode, "confirm_force": confirm},
            blocking=True, context=context,
        )

    with pytest.raises(ServiceValidationError):
        await resume(operator)
    await bind(hass, gx, entry)
    for context in (None, Context(user_id=user.id, parent_id="automation")):
        with pytest.raises(ServiceValidationError):
            await resume(context)
    with pytest.raises(ServiceValidationError):
        await resume(operator, mode="auto")
    with pytest.raises(ServiceValidationError):
        await resume(operator, confirm=False)
    soc = "sensor.victron_charge_control_battery_soc"
    await gx.control(lost_soc=True)
    await eventually(lambda: hass.states.is_state(soc, "unavailable"))
    with pytest.raises(ServiceValidationError):
        await resume(operator)
    assert hass.states.is_state(MODE, "off")
    assert (await status(hass))["resume_mode"] == "force_charge"
    assert writes == []
    await gx.control(lost_soc=False)
    await eventually(lambda: hass.states.is_state(soc, "65"))
    await resume(operator)
    await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 3000)
    assert hass.states.is_state(MODE, "force_charge")
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"gx_resume_{entry.entry_id}")
    await set_mode(hass, "off")
    with pytest.raises(ServiceValidationError):
        await resume(operator)
    assert hass.states.is_state(MODE, "off")
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not hass.services.has_service(DOMAIN, "resume_gx_mode")


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize("action", [
    {"action": f"{DOMAIN}.resume_gx_mode", "data": {"mode": "force_charge", "confirm_force": True}},
    {"action": f"{DOMAIN}.set_gx_mode", "data": {"mode": "force_charge"}},
    {"action": "select.select_option", "data": {"entity_id": MODE, "option": "force_charge"}},
])
async def test_user_script_cannot_make_first_mode_choice(controller_hass, gx, writes, action):
    hass = controller_hass
    entry = await upgrade(hass, gx, mode="force_charge")
    await bind(hass, gx, entry)
    user = await hass.auth.async_create_user("Operator")
    await reject_operator_script(hass, Context(user_id=user.id), [action])
    assert hass.states.is_state(MODE, "off")
    assert (await status(hass))["resume_mode"] == "force_charge"
    assert writes == []
