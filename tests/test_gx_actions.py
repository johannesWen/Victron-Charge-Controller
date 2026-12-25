"""Direct GX operation through Home Assistant and the isolated broker."""

import asyncio
from contextlib import asynccontextmanager
import json

import pytest
import voluptuous as vol
from homeassistant.components import persistent_notification
from homeassistant.core import callback
from homeassistant.data_entry_flow import InvalidData
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from custom_components.victron_charge_control.const import DOMAIN
from custom_components.victron_charge_control.victron.control import Targets
from dev.gx.tests.test_protocol import RAM, connection, drop, eventually, traffic

from .test_config_flow import flow_hass as flow_hass
from .test_gx_flow import gx as gx, gx_entry


@asynccontextmanager
async def bound_entry(hass, gx):
    """Run a bound entry for the duration of a broker scenario."""
    entry = gx_entry(gx, binding={"settings": "0", "hub4": "0"})
    await hass.config_entries.async_add(entry)
    try:
        yield entry
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_watchdog_options_apply_on_startup_without_enabling_control(flow_hass, gx):
    hass, _ = flow_hass
    async with bound_entry(hass, gx) as entry:
        key = "safety_startup_grace_seconds"
        manager = hass.config_entries.options
        for current, value in ((90, 0), (0, 600), (600, 91)):
            form = await manager.async_init(entry.entry_id)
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
async def test_unpriced_entry_is_read_only_even_with_optimized_ess(flow_hass, gx):
    hass, _ = flow_hass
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
async def test_manual_idle_and_off_through_ha_actions(flow_hass, gx):
    hass, _ = flow_hass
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
def notifications(flow_hass):
    """Observe the HA persistent-notification stream across entry reloads."""
    hass, _ = flow_hass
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
async def test_disconnect_latches_off_and_notifies_again_on_reload(flow_hass, gx, notifications):
    hass, _ = flow_hass
    async with bound_entry(hass, gx) as entry:
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 0)
        await gx.control(mqtt_outage=True)
        await eventually(lambda: entry.runtime_data.status is None)
        await eventually(lambda: bool(notifications))
        stopped = await status(hass)
        assert stopped["mode"] == "off"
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
async def test_user_release_rechecks_health_and_requires_separate_mode_action(flow_hass, gx, notifications):
    hass, _ = flow_hass
    async with bound_entry(hass, gx) as entry:
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 0)
        await gx.control(lost_soc=True)
        await eventually(lambda: entry.runtime_data.control.latched)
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
        assert (await status(hass))["reason"] is None
        await set_mode(hass, "manual")
        assert (await status(hass))["mode"] == "manual"


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
async def test_confirmed_takeover_creates_persistent_repair_until_user_release(flow_hass, gx):
    hass, _ = flow_hass
    registry = ir.async_get(hass)
    async with bound_entry(hass, gx) as entry:
        await set_mode(hass, "manual")
        await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 0)
        async with connection(gx, "other-controller") as other:
            other.publish("W/aabbccddeeff/hub4/0/Overrides/Setpoint", '{"value":450}')
            await eventually(lambda: entry.runtime_data.control.latched)
        [repair] = registry.issues.values()
        assert repair.config_entry_id == entry.entry_id
        assert repair.is_persistent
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
async def test_broker_cycle_with_owned_hold_reconnect_and_blocked_cleanup(flow_hass, gx):
    """Trace real commands and reports across channel loss, DESS and entry reload."""
    hass, _ = flow_hass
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
            # Exercise the planner's public input without exposing raw targets to HA.
            assert entry.runtime_data.control.select("manual", Targets(ram=6500, hold=True))
            await eventually(lambda: entry.runtime_data.status.readings["ram"].value == 5000)
            assert trace.index(("N", permanent, 0)) < trace.index(("W", RAM, 5000))
            ram = (await status(hass))["commands"]["ram"]
            assert ram["requested"] == 6500 and ram["value"] == 5000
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
            assert not control.select("auto")
            with pytest.raises(ServiceValidationError):
                await set_mode(hass, "manual")
            assert len(writes()) == 5

            await gx.control(dess=False)
            await eventually(lambda: not control.cleanup)
            await asyncio.sleep(5.3)
            assert sorted(writes()[5:]) == sorted([(RAM, 0), (hold, -1)])
            assert not control.select("auto")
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
async def test_loss_of_safety_storage_blocks_control_without_losing_monitoring(flow_hass, gx):
    hass, _ = flow_hass
    entry = gx_entry(gx, binding={"settings": "0", "hub4": "0"})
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
async def test_entry_rebind_cannot_transfer_cleanup_to_another_actuator(flow_hass, gx):
    hass, _ = flow_hass
    entry = gx_entry(gx, binding={"settings": "0", "hub4": "0"})
    await hass.config_entries.async_add(entry)
    assert entry.runtime_data.control.select("manual", Targets(ram=1000, hold=True))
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
async def test_release_form_cannot_clear_a_later_stop_with_the_same_reason(flow_hass, gx):
    hass, _ = flow_hass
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


async def test_review_adds_import_source_to_approved_binding(flow_hass, gx):
    hass, _ = flow_hass
    manager = hass.config_entries.flow
    menu = await manager.async_init(DOMAIN, context={"source": "user"})
    flow_id = menu["flow_id"]
    await manager.async_configure(flow_id, {"next_step_id": "connect"})
    await manager.async_configure(flow_id, {
        "host": "127.0.0.1", "port": gx.port, "security": "password",
    })
    await manager.async_configure(flow_id, {})
    review = await manager.async_configure(flow_id, {
        "username": gx.username, "password": gx.password,
    })
    assert review["step_id"] == "review"
    result = await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
    entry = result["result"]
    try:
        assert entry.data["epex_spot_entity"] == "sensor.epex_spot"
        assert "epex_spot_entity" not in entry.data["binding"]
        assert (await status(hass))["mode"] == "off"
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert not any(path.startswith("W/") for _, path in traffic(gx))
