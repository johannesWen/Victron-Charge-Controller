"""Direct GX operation through Home Assistant and the isolated broker."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import json

import pytest
import voluptuous as vol
from homeassistant.components import persistent_notification
from homeassistant.core import Context, callback
from homeassistant.data_entry_flow import InvalidData
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.service import async_get_all_descriptions
from homeassistant.helpers.translation import async_get_translations
from homeassistant.helpers.storage import Store
from homeassistant.setup import async_setup_component

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import RAM, connection, drop, eventually, traffic

from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry, gx_review


MODE = "select.victron_charge_control_control_mode"


def configured_entry(hass, gx):
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    return gx_entry(
        gx, binding={"settings": "0", "hub4": "0"}, epex_spot_entity="sensor.epex_spot",
    )


@asynccontextmanager
async def bound_entry(hass, gx):
    """Run a bound entry for the duration of a broker scenario."""
    entry = configured_entry(hass, gx)
    await hass.config_entries.async_add(entry)
    try:
        yield entry
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_watchdog_options_apply_on_startup_without_enabling_control(gx, controller_hass):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        key = "safety_startup_grace_seconds"
        manager = hass.config_entries.options
        for current, value in ((90, 0), (0, 600), (600, 91)):
            menu = await manager.async_init(entry.entry_id)
            form = await manager.async_configure(menu["flow_id"], {"next_step_id": "gx_watchdog"})
            assert form["data_schema"]({}) == {key: current}
            for invalid in (-1, 601, True):
                with pytest.raises(InvalidData):
                    await manager.async_configure(form["flow_id"], {key: invalid})
            invalid = await manager.async_configure(form["flow_id"], {key: 1.5})
            assert invalid["errors"] == {key: "whole_seconds"}
            result = await manager.async_configure(form["flow_id"], {key: value})
            assert result["type"] == "create_entry"
            assert entry.options[key] == value
        assert not any(path.startswith("W/") for _, path in traffic(gx))


OPTIMIZED = {
    "settings/0/Settings/CGwacs/Hub4Mode": 1,
    "settings/0/Settings/CGwacs/BatteryLife/State": 8,
    **{f"settings/0/Settings/CGwacs/BatteryLife/Schedule/Charge/{slot}/Day": -1
       for slot in range(5)},
}


async def set_mode(hass, mode):
    await hass.services.async_call(DOMAIN, "set_gx_mode", {"mode": mode}, blocking=True)


async def status(hass):
    return await hass.services.async_call(
        DOMAIN, "gx_control_status", blocking=True, return_response=True
    )


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_unpriced_entry_is_read_only_even_with_optimized_ess(gx, controller_hass):
    hass = controller_hass
    entry = gx_entry(gx, binding={"settings": "0", "hub4": "0"})
    await hass.config_entries.async_add(entry)
    try:
        assert entry.runtime_data.status.readings["soc"].value == 65
        with pytest.raises(ServiceValidationError):
            await set_mode(hass, "manual")
        assert (await status(hass))["mode"] == "off"
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_manual_idle_and_off_through_ha_actions(gx, controller_hass):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        assert (await status(hass))["mode"] == "off"
        assert not any(path.startswith("W/") for _, path in traffic(gx))
        with pytest.raises(vol.Invalid):
            await hass.services.async_call(
                DOMAIN, "set_gx_mode", {"mode": "manual", "ram": 500}, blocking=True
            )
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 0)
        active = await status(hass)
        assert active["mode"] == "manual"
        assert hass.states.is_state(MODE, "manual")
        assert active["commands"]["ram"]["state"] == "confirmed"
        assert active["commands"]["ram"]["observation"]["value"] == 0
        assert [path for _, path in traffic(gx) if path.startswith("W/")] == [
            "W/aabbccddeeff/settings/0/Settings/CGwacs/AcPowerSetPoint",
            "W/aabbccddeeff/hub4/0/Overrides/Setpoint",
        ]
        await set_mode(hass, "off")
        assert (await status(hass))["mode"] == "off"
    assert not hass.services.has_service(DOMAIN, "set_gx_mode")
    assert not hass.services.has_service(DOMAIN, "gx_control_status")


@pytest.fixture
def notifications(controller_hass):
    """Observe the HA persistent-notification stream across entry reloads."""
    hass = controller_hass
    active = {}

    @callback
    def receive(update, changed):
        if update == persistent_notification.UpdateType.REMOVED:
            for key in changed:
                active.pop(key, None)
        else:
            active.update(changed)

    unsubscribe = persistent_notification.async_register_callback(hass, receive)
    yield active
    unsubscribe()


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_disconnect_latches_off_and_notifies_again_on_reload(gx, controller_hass, notifications):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 0)
        await gx.control(mqtt_outage=True)
        await eventually(lambda: entry.runtime_data.status is None)
        await eventually(lambda: bool(notifications))
        stopped = await status(hass)
        assert stopped["mode"] == "off"
        await eventually(lambda: hass.states.is_state(MODE, "off"))
        assert stopped["cleanup"]
        [note] = notifications.values()
        for detail in ("manual", stopped["reason"], *stopped["cleanup"]):
            assert detail in note["message"]
        persistent_notification.async_dismiss_all(hass)
        await hass.config_entries.async_reload(entry.entry_id)
        [restored] = notifications.values()
        assert restored["message"] == note["message"]
        await gx.control(mqtt_outage=False)
        await hass.config_entries.async_reload(entry.entry_id)
        assert notifications
        with pytest.raises(ServiceValidationError):
            await set_mode(hass, "manual")
        assert (await status(hass))["mode"] == "off"


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_user_release_rechecks_health_and_requires_separate_mode_action(gx, controller_hass, notifications):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 0)
        await gx.control(lost_soc=True)
        await eventually(lambda: entry.runtime_data.control.latched)
        stopped = await status(hass)
        event = stopped["last_watchdog"]
        assert event["reason"] == stopped["reason"] == "Unavailable GX readings: soc"
        assert event["previous_mode"] == "manual"
        assert datetime.fromisoformat(event["timestamp"]).utcoffset() == timedelta(0)
        with pytest.raises(vol.Invalid):
            await set_mode(hass, "release")
        manager = hass.config_entries.options
        menu = await manager.async_init(entry.entry_id)
        assert "gx_release" in menu["menu_options"]
        flow_id = menu["flow_id"]
        form = await manager.async_configure(flow_id, {"next_step_id": "gx_release"})
        assert form["description_placeholders"]["reason"] == (await status(hass))["reason"]
        refused = await manager.async_configure(flow_id, {})
        assert refused["errors"] == {"base": "release_blocked"}
        await gx.control(lost_soc=False)
        await eventually(lambda: not entry.runtime_data.control.blocker and not entry.runtime_data.control.cleanup)
        with pytest.raises(ServiceValidationError):
            await set_mode(hass, "manual")
        result = await manager.async_configure(flow_id, {})
        assert result["type"] == "create_entry"
        assert not notifications
        assert (await status(hass))["mode"] == "off"
        await hass.config_entries.async_reload(entry.entry_id)
        restored = await status(hass)
        assert restored["reason"] is None
        assert restored["last_watchdog"] == event
        await set_mode(hass, "manual")
        assert (await status(hass))["mode"] == "manual"


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_confirmed_takeover_creates_persistent_repair_until_user_release(gx, controller_hass):
    hass = controller_hass
    registry = ir.async_get(hass)
    async with bound_entry(hass, gx) as entry:
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 0)
        async with connection(gx, "other-controller") as other:
            other.publish("W/aabbccddeeff/hub4/0/Overrides/Setpoint", '{"value":450}')
            await eventually(lambda: entry.runtime_data.control.latched)
        [repair] = [issue for issue in registry.issues.values() if issue.domain == DOMAIN]
        assert repair.config_entry_id == entry.entry_id
        assert repair.is_persistent
        # HA adds persistent issue records to every diagnostics download.
        assert "aabbccddeeff" not in json.dumps(repair.to_json())
        await hass.config_entries.async_reload(entry.entry_id)
        assert registry.async_get_issue(DOMAIN, repair.issue_id)
        assert entry.runtime_data.status.readings["ram"].value == 450
        await gx.control(restart=True)
        await eventually(lambda: not entry.runtime_data.control.cleanup)
        manager = hass.config_entries.options
        menu = await manager.async_init(entry.entry_id)
        await manager.async_configure(menu["flow_id"], {"next_step_id": "gx_release"})
        result = await manager.async_configure(menu["flow_id"], {})
        assert result["type"] == "create_entry"
        assert not registry.async_get_issue(DOMAIN, repair.issue_id)


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_broker_cycle_with_owned_hold_reconnect_and_blocked_cleanup(gx, controller_hass):
    """Trace real commands and reports across channel loss, DESS and entry reload."""
    hass = controller_hass
    permanent = "settings/0/Settings/CGwacs/AcPowerSetPoint"
    hold = "hub4/0/Overrides/MaxDischargePower"
    trace = []
    subscribed = asyncio.Event()
    loop = asyncio.get_running_loop()

    def observe(client, userdata, message):
        op, _, path = message.topic.split("/", 2)
        value = json.loads(message.payload)["value"]
        loop.call_soon_threadsafe(trace.append, (op, path, value))

    def writes():
        return [(path, value) for op, path, value in trace if op == "W"]

    async with bound_entry(hass, gx) as entry:
        async with connection(gx, "cycle-recorder") as recorder:
            recorder.on_subscribe = lambda *_: loop.call_soon_threadsafe(subscribed.set)
            recorder.on_message = observe
            recorder.subscribe([("W/aabbccddeeff/#", 0), (f"N/aabbccddeeff/{permanent}", 0)])
            await asyncio.wait_for(subscribed.wait(), 2)
            await gx.control(write_mode="delay")
            charge = "number.victron_charge_control_charge_power"
            await hass.services.async_call("number", "set_value", {
                "entity_id": charge, "value": 6500,
            }, blocking=True)
            await hass.services.async_call("switch", "turn_on", {
                "entity_id": "switch.victron_charge_control_disable_discharge",
            }, blocking=True)
            await set_mode(hass, "force_charge")
            await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 5000)
            assert trace.index(("N", permanent, 0)) < trace.index(("W", RAM, 5000))
            ram = (await status(hass))["commands"]["ram"]
            assert float(hass.states.get(charge).state) == 6500
            assert ram["requested"] == ram["value"] == 5000
            await gx.control(write_mode="normal")
            await asyncio.sleep(5.3)
            assert writes().count((permanent, 0)) == 1
            assert writes().count((RAM, 5000)) == writes().count((hold, 0)) == 2

            [observer] = {sender for sender, _ in traffic(gx) if sender.startswith("vcc-")}
            await drop(gx, observer)
            await eventually(lambda: entry.runtime_data.control.latched)
            await gx.control(dess=True)
            await eventually(lambda: entry.runtime_data.status is not None)
            assert not entry.runtime_data.status.guards.clear
            await hass.config_entries.async_reload(entry.entry_id)
            control = entry.runtime_data.control
            assert control.latched and "hold" in control.cleanup
            with pytest.raises(ServiceValidationError):
                await hass.services.async_call("select", "select_option", {
                    "entity_id": MODE, "option": "auto",
                }, blocking=True)
            assert hass.states.is_state(MODE, "off")
            with pytest.raises(ServiceValidationError):
                await set_mode(hass, "manual")
            assert len(writes()) == 5

            await gx.control(dess=False)
            await eventually(lambda: not control.cleanup)
            await asyncio.sleep(5.3)
            assert sorted(writes()[5:]) == sorted([(RAM, 0), (hold, -1)])
            with pytest.raises(ServiceValidationError):
                await hass.services.async_call("select", "select_option", {
                    "entity_id": MODE, "option": "auto",
                }, blocking=True)
            assert hass.states.is_state(MODE, "off")
            manager = hass.config_entries.options
            menu = await manager.async_init(entry.entry_id)
            await manager.async_configure(menu["flow_id"], {"next_step_id": "gx_release"})
            assert (await manager.async_configure(menu["flow_id"], {}))["type"] == "create_entry"
            assert control.mode == "off" and not control.latched
            assert len(writes()) == 7
            await set_mode(hass, "manual")
            await eventually(lambda: len(writes()) >= 8)
            assert writes()[7:] == [(RAM, 0)]
            assert [topic for _, topic in traffic(gx) if topic.startswith("W/")] == [
                f"W/aabbccddeeff/{path}" for path, _ in writes()
            ]


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_loss_of_safety_storage_blocks_control_without_losing_monitoring(gx, controller_hass):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    await hass.config_entries.async_add(entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await Store(hass, 1, f"{DOMAIN}.gx_control.{entry.entry_id}").async_remove()
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        assert entry.runtime_data.status.readings["soc"].value == 65
        stopped = await status(hass)
        assert stopped["latched"] and "storage" in stopped["blocker"]
        with pytest.raises(ServiceValidationError):
            await set_mode(hass, "manual")
        assert not any(path.startswith("W/") for _, path in traffic(gx))
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("gx", [{"reports": {
    **OPTIMIZED,
    "hub4/1/Overrides/Setpoint": None,
    "hub4/1/Overrides/MaxDischargePower": 0,
}}], indirect=True)
async def test_entry_rebind_cannot_transfer_cleanup_to_another_actuator(gx, controller_hass):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    await hass.config_entries.async_add(entry)
    await hass.services.async_call("switch", "turn_on", {
        "entity_id": "switch.victron_charge_control_disable_discharge",
    }, blocking=True)
    await set_mode(hass, "force_charge")
    await eventually(lambda: entry.runtime_data.status.readings["hold"].value == 0)
    await gx.control(dess=True)
    await eventually(lambda: entry.runtime_data.control.latched)
    assert await hass.config_entries.async_unload(entry.entry_id)
    previous = entry.data
    await gx.control(dess=False)
    hass.config_entries.async_update_entry(
        entry, data={**previous, "binding": {"settings": "0", "hub4": "1"}},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        assert entry.runtime_data.status.readings["hold"].value == 0
        assert (await status(hass))["latched"]
        with pytest.raises(ServiceValidationError):
            await set_mode(hass, "manual")
        assert not any(topic.startswith("W/aabbccddeeff/hub4/1/") for _, topic in traffic(gx))
        hass.config_entries.async_update_entry(entry, data=dict(previous))
        assert await hass.config_entries.async_reload(entry.entry_id)
        await eventually(lambda: entry.runtime_data.status.readings["hold"].value == -1)
        assert (await status(hass))["latched"]
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_release_form_cannot_clear_a_later_stop_with_the_same_reason(gx, controller_hass):
    hass = controller_hass
    manager = hass.config_entries.options

    async def trip_and_recover():
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.control.commands.latest.get("ram")
                         and entry.runtime_data.control.commands.latest["ram"].state == "confirmed")
        await gx.control(lost_soc=True)
        await eventually(lambda: entry.runtime_data.control.latched)
        await gx.control(lost_soc=False)
        await eventually(lambda: not entry.runtime_data.control.blocker and not entry.runtime_data.control.cleanup)

    async with bound_entry(hass, gx) as entry:
        await trip_and_recover()
        stale = await manager.async_init(entry.entry_id)
        await manager.async_configure(stale["flow_id"], {"next_step_id": "gx_release"})
        current = await manager.async_init(entry.entry_id)
        await manager.async_configure(current["flow_id"], {"next_step_id": "gx_release"})
        assert (await manager.async_configure(current["flow_id"], {}))["type"] == "create_entry"
        await trip_and_recover()
        result = await manager.async_configure(stale["flow_id"], {})
        assert result["type"] == "abort" and result["reason"] == "stop_changed"
        assert (await status(hass))["latched"]


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_confirm_refreshes_ess_and_grid_after_input_steps(gx, controller_hass):
    """The capability check is a closed snapshot while prices and inputs are edited."""
    hass = controller_hass
    manager = hass.config_entries.flow
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    await gx.control(dess=True)
    review = await gx_review(hass, gx)
    assert "Dynamic ESS enabled" in review["description_placeholders"]["guards"]
    flow_id = review["flow_id"]
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "prices"
    await gx.control(dess=False, grid=-765)
    assert (await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"}))["step_id"] == "inputs"
    confirm = await manager.async_configure(flow_id, {})
    assert confirm["step_id"] == "confirm"
    preview = confirm["description_placeholders"]
    assert preview["guards"] == "Optimized with BatteryLife"
    assert "3 phases · -765 W" in preview["grid"]

    await gx.control(dess=True, phase_loss=True)
    refreshed = await manager.async_configure(flow_id, {"refresh": True})
    assert refreshed["step_id"] == "confirm"
    assert refreshed["data_schema"]({}) == {"refresh": False}
    snapshot = refreshed["description_placeholders"]
    assert "Dynamic ESS enabled" in snapshot["guards"]
    assert "3 phases · missing" in snapshot["grid"]
    translations = await async_get_translations(hass, "en", "config", [DOMAIN])
    step = f"component.{DOMAIN}.config.step.confirm"
    assert "without saving" in translations[f"{step}.data.refresh"]
    assert "UTC" in translations[f"{step}.description"].format_map(snapshot)
    assert not hass.config_entries.async_entries(DOMAIN)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_new_ess_conflict_at_save_requires_review_before_monitoring(gx, controller_hass):
    hass = controller_hass
    manager = hass.config_entries.flow
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    flow_id = (await gx_review(hass, gx))["flow_id"]
    await manager.async_configure(flow_id, {"meter": "none"})
    await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
    confirm = await manager.async_configure(flow_id, {"power_limit": 1234})
    assert confirm["description_placeholders"]["guards"] == "Optimized with BatteryLife"

    await gx.control(dess=True)
    retry = await manager.async_configure(flow_id, {})
    assert retry["type"] == "form" and retry["step_id"] == "confirm"
    assert retry["errors"] == {"base": "gx_checks_changed"}
    assert "Dynamic ESS enabled" in retry["description_placeholders"]["guards"]
    assert not hass.config_entries.async_entries(DOMAIN)
    entry = (await manager.async_configure(flow_id, {}))["result"]
    assert entry.data["binding"]["meter"] == "none"
    assert entry.options["power_limit"] == 1234
    assert hass.states.is_state(MODE, "off")
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_mode_change_during_confirmation_requires_review(gx, controller_hass):
    hass = controller_hass
    manager = hass.config_entries.flow
    async with bound_entry(hass, gx) as entry:
        form = await manager.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
        flow_id = form["flow_id"]
        await manager.async_configure(flow_id, {})
        await manager.async_configure(flow_id, {})
        await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
        confirm = await manager.async_configure(flow_id, {"power_limit": 1234})
        assert confirm["description_placeholders"]["mode"] == "Off"
        await set_mode(hass, "force_charge")
        retry = await manager.async_configure(flow_id, {})
        assert retry["type"] == "form" and retry["step_id"] == "confirm"
        assert retry["description_placeholders"]["mode"] == "Force Charge"
        assert retry["description_placeholders"]["power"] == "1234"
        assert "power_limit" not in entry.options
        manager.async_abort(flow_id)


async def test_review_adds_import_source_to_approved_binding(gx, controller_hass):
    hass = controller_hass
    manager = hass.config_entries.flow
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    review = await gx_review(hass, gx)
    flow_id = review["flow_id"]
    assert review["step_id"] == "review"
    prices = await manager.async_configure(flow_id, {})
    assert prices["step_id"] == "prices"
    with pytest.raises(InvalidData):
        await manager.async_configure(flow_id, {})
    retry = await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.missing"})
    assert retry["errors"] == {"epex_spot_entity": "entity_not_found"}
    inputs = await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
    assert inputs["step_id"] == "inputs"
    confirm = await manager.async_configure(flow_id, {})
    assert confirm["step_id"] == "confirm"
    assert "sensor.epex_spot" in str(confirm["description_placeholders"])
    assert "password" in str(confirm["description_placeholders"])
    assert gx.password not in str(confirm)
    assert not hass.config_entries.async_entries(DOMAIN)
    result = await manager.async_configure(flow_id, {})
    entry = result["result"]
    try:
        assert hass.states.is_state(MODE, "off")
        assert entry.data["epex_spot_entity"] == "sensor.epex_spot"
        assert "epex_spot_entity" not in entry.data["binding"]
        assert (await status(hass))["mode"] == "off"
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_export_price_loss_is_visible_until_prices_recover(gx, controller_hass):
    hass = controller_hass
    feed = "sensor.victron_charge_control_grid_feed_in_status"
    async with bound_entry(hass, gx):
        await hass.services.async_call("switch", "turn_on", {
            "entity_id": "switch.victron_charge_control_grid_feed_in_control",
        }, blocking=True)
        await set_mode(hass, "manual")
        hass.states.async_set("sensor.epex_spot", "unavailable")
        await eventually(lambda: hass.states.is_state(feed, "Price unavailable"))
        hass.states.async_set("sensor.epex_spot", "-1", {"unit_of_measurement": "ct/kWh"})
        await eventually(lambda: hass.states.is_state(feed, "reduced"))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_restored_stop_never_echoes_arbitrary_storage_text(gx, controller_hass, notifications):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    secret = "sample-password-221"
    await Store(hass, 1, f"{DOMAIN}.gx_control.{entry.entry_id}").async_save({
        "target": {"installation_id": "aabbccddeeff", "settings": "0", "hub4": "0"},
        "state": {
            "hold": False, "permanent": False, "reason": f"Unavailable GX readings: {secret}",
            "previous_mode": "manual", "conflict": False, "ram": None, "recheck_ram": False,
            "feed_unverified": False,
        },
    })
    await hass.config_entries.async_add(entry)
    stopped = await status(hass)
    assert stopped["latched"] and stopped["last_watchdog"]["previous_mode"] == "manual"
    assert stopped["last_watchdog"]["timestamp"] is None
    assert secret not in str(stopped)
    assert secret not in str(notifications)


async def reject_operator_script(hass, operator, sequence):
    """Run a real HA script with the same user context as a direct action."""
    assert await async_setup_component(hass, "script", {
        "script": {"operator_script": {"sequence": sequence}},
    })
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("script", "operator_script", blocking=True, context=operator)


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_release_action_requires_direct_operator_and_current_healthy_stop(gx, controller_hass):
    hass = controller_hass
    user = await hass.auth.async_create_user("Operator")
    operator = Context(user_id=user.id)

    async def release(stop, context):
        await hass.services.async_call(
            DOMAIN, "release_gx_stop", {"stop_id": stop}, blocking=True, context=context,
        )

    async with bound_entry(hass, gx) as entry:
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 0)
        await gx.control(lost_soc=True)
        await eventually(lambda: hass.states.is_state(MODE, "off"))
        stopped = await status(hass)
        stop_id = stopped["stop_id"]
        assert stop_id and stopped["latched"]
        with pytest.raises(ServiceValidationError):
            await release(stop_id, operator)
        await gx.control(lost_soc=False)
        await eventually(lambda: not entry.runtime_data.control.blocker and not entry.runtime_data.control.cleanup)
        before = [path for _, path in traffic(gx) if path.startswith("W/")]
        for context in (None, Context(user_id=user.id, parent_id="automation")):
            with pytest.raises(ServiceValidationError):
                await release(stop_id, context)
        with pytest.raises(ServiceValidationError):
            await release("invalid", operator)
        await reject_operator_script(hass, operator, [
            {"action": f"{DOMAIN}.gx_control_status", "response_variable": "stop"},
            {"action": f"{DOMAIN}.release_gx_stop", "data": {"stop_id": "{{ stop.stop_id }}"}},
        ])
        assert (await status(hass))["latched"]
        await release(stop_id, operator)
        released = await status(hass)
        assert not released["latched"] and released["stop_id"] is None
        assert released["mode"] == "off" and hass.states.is_state(MODE, "off")
        assert released["last_watchdog"] == stopped["last_watchdog"]
        assert [path for _, path in traffic(gx) if path.startswith("W/")] == before
    assert not hass.services.has_service(DOMAIN, "release_gx_stop")


async def test_recovery_actions_explain_their_inputs_in_ha(gx, controller_hass):
    hass = controller_hass
    async with bound_entry(hass, gx):
        services = (await async_get_all_descriptions(hass))[DOMAIN]
        translations = await async_get_translations(hass, "en", "services", [DOMAIN])
        for action, fields in (
            ("release_gx_stop", {"stop_id"}),
            ("resume_gx_mode", {"mode", "confirm_force"}),
        ):
            assert set(services[action]["fields"]) == fields
            key = f"component.{DOMAIN}.services.{action}"
            assert translations[f"{key}.name"]
            assert translations[f"{key}.description"]
            for field in fields:
                assert translations[f"{key}.fields.{field}.description"]
        assert "Off" in translations[f"component.{DOMAIN}.services.release_gx_stop.description"]
        assert "Force" in translations[f"component.{DOMAIN}.services.resume_gx_mode.fields.confirm_force.name"]


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_guard_conflict_stop_preserves_reason_on_reload(gx, controller_hass):
    hass = controller_hass
    async with bound_entry(hass, gx) as entry:
        await set_mode(hass, "manual")
        async with connection(gx, "test-guard") as publisher:
            publisher.publish("N/aabbccddeeff/system/0/DynamicEss/ChargeControlAcquired", '{"value":1}')
            await eventually(lambda: hass.states.is_state(MODE, "off"))
        stopped = await status(hass)
        assert stopped["reason"] == "Dynamic ESS acquired control"
        assert await hass.config_entries.async_reload(entry.entry_id)
        restored = await status(hass)
        assert restored["reason"] == stopped["reason"]
        assert restored["last_watchdog"] == stopped["last_watchdog"]
