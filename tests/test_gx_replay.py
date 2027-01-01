"""Replay v2 user actions against an isolated GX through actual HA platforms."""

import asyncio
import json
from contextlib import asynccontextmanager
from itertools import groupby

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import RAM, connection, eventually, traffic

from .test_gx_actions import OPTIMIZED, status as gx_status
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry

HOLD = "hub4/0/Overrides/MaxDischargePower"
MODE = "select.victron_charge_control_control_mode"
ACTION = "sensor.victron_charge_control_desired_action"
BINDING = {
    "settings": "0", "hub4": "0", "meter": "30",
    "phase_count": "3", "grid_source": "phases", "recovery": False,
}
FORWARD = "grid/30/Ac/Energy/Forward"
REVERSE = "grid/30/Ac/Energy/Reverse"
pytestmark = pytest.mark.parametrize("gx", [{
    "reports": {**OPTIMIZED, FORWARD: 100, REVERSE: 20},
}], indirect=True)


@pytest.fixture
def slot_hour(monkeypatch):
    """Keep schedule edits in the same hour without stopping the MQTT clock."""
    now = dt_util.now()
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: now)
    return now.hour


@asynccontextmanager
async def record_gx(gx, topics, frame):
    """Subscribe before the controller starts and collect frames in broker order."""
    records = []
    subscribed = asyncio.Event()
    loop = asyncio.get_running_loop()

    def record(client, userdata, message):
        op, _, path = message.topic.split("/", 2)
        value = json.loads(message.payload)["value"]
        loop.call_soon_threadsafe(records.append, frame(op, path, value))

    async with connection(gx, "replay") as recorder:
        recorder.on_subscribe = lambda *_: loop.call_soon_threadsafe(subscribed.set)
        recorder.on_message = record
        recorder.subscribe([(topic, 0) for topic in topics])
        await asyncio.wait_for(subscribed.wait(), 2)
        yield records


def record_writes(gx):
    """Observe every command including identical refreshes and unexpected targets."""
    return record_gx(gx, ["W/#"], lambda op, path, value: (path, value))


@pytest.fixture
async def writes(gx):
    async with record_writes(gx) as records:
        yield records


async def select_mode(hass, mode):
    await hass.services.async_call(
        "select", "select_option", {"entity_id": MODE, "option": mode}, blocking=True,
    )
    assert hass.states.is_state(MODE, mode)


async def switch(hass, key, enabled):
    await hass.services.async_call(
        "switch", "turn_on" if enabled else "turn_off",
        {"entity_id": f"switch.victron_charge_control_{key}"}, blocking=True,
    )


async def wait_for_write(writes, path, value):
    """Allow a full five-second refresh, including broker delivery."""
    async with asyncio.timeout(8):
        while (path, value) not in writes:
            await asyncio.sleep(0.02)


async def start(hass, gx, **options):
    hass.states.async_set("sensor.epex_spot", "8", {"unit_of_measurement": "ct/kWh"})
    entry = gx_entry(gx, binding=BINDING, epex_spot_entity="sensor.epex_spot", **options)
    await hass.config_entries.async_add(entry)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.is_state(MODE, "off")


async def test_same_target_review_and_reload_resume_force_charge_at_lower_limit(gx, controller_hass, writes):
    hass = controller_hass
    await start(hass, gx)
    [entry] = hass.config_entries.async_entries(DOMAIN)
    await select_mode(hass, "force_charge")
    await wait_for_write(writes, RAM, 3000)

    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
    flow_id = form["flow_id"]
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "review"
    await manager.async_configure(flow_id, {})
    await manager.async_configure(flow_id, {"epex_spot_entity": "sensor.epex_spot"})
    confirm = await manager.async_configure(flow_id, {"power_limit": 1234})
    assert confirm["step_id"] == "confirm"
    translations = await async_get_translations(hass, "en", "config", [DOMAIN])
    template = translations[f"component.{DOMAIN}.config.step.confirm.description"]
    description = template.format_map(confirm["description_placeholders"])
    assert "Force Charge" in description and "can resume" in description
    assert "1234 W" in description and "Previous mode" not in description
    assert "Saved v2 mode" not in description
    assert {value for path, value in writes if path == RAM} == {3000}

    saved = await manager.async_configure(flow_id, {})
    assert saved["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    await wait_for_write(writes, RAM, 1234)
    assert hass.states.is_state(MODE, "force_charge")
    assert hass.states.is_state(ACTION, "charge")
    assert entry.data["binding"] == BINDING
    assert entry.options["power_limit"] == 1234
    # Ignore periodic refreshes at the same value, but no intervening targets.
    ram = (value for path, value in writes if path == RAM)
    assert [value for value, _ in groupby(ram)] == [3000, 0, 1234]


async def test_force_charge_pauses_at_max_soc_without_releasing_hold(gx, controller_hass, writes):
    hass = controller_hass
    await start(hass, gx)
    await switch(hass, "disable_discharge", True)
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    await select_mode(hass, "force_charge")
    await eventually(lambda: (RAM, 3000) in writes and (HOLD, 0) in writes)
    assert hass.states.is_state(ACTION, "charge")

    writes.clear()
    await gx.control(soc=95)
    await eventually(lambda: (RAM, 0) in writes)
    await eventually(lambda: hass.states.is_state(ACTION, "idle"))
    await wait_for_write(writes, HOLD, 0)
    assert set(writes) == {(RAM, 0), (HOLD, 0)}
    await select_mode(hass, "off")
    await eventually(lambda: (HOLD, -1) in writes)


async def test_force_discharge_stages_and_cutoff(gx, controller_hass, writes):
    hass = controller_hass
    hass.states.async_set("sensor.surplus", "1000", {"unit_of_measurement": "W"})
    await start(hass, gx, solar_surplus_entity="sensor.surplus")
    await select_mode(hass, "force_discharge")
    await wait_for_write(writes, RAM, -4000)
    assert (RAM, -3000) not in writes
    await gx.control(soc=10)
    await wait_for_write(writes, RAM, -1000)
    await gx.control(soc=8)
    await wait_for_write(writes, RAM, 0)
    await eventually(lambda: hass.states.is_state(ACTION, "idle"))
    assert not any(path == HOLD for path, _ in writes)


async def test_solar_only_release_after_min_soc(gx, controller_hass, writes):
    """Revisit 20.1% after touching Min SOC and stay solar-only through 22%."""
    hass = controller_hass
    hass.states.async_set("sensor.surplus", "1500", {"unit_of_measurement": "W"})
    await start(hass, gx, solar_surplus_entity="sensor.surplus")
    await hass.services.async_call("number", "set_value", {
        "entity_id": "number.victron_charge_control_min_soc", "value": 20,
    }, blocking=True)
    await select_mode(hass, "force_discharge")
    await wait_for_write(writes, RAM, -4500)

    for soc, target in ((20.1, -4500), (20, -1500), (20.1, -1500), (22, -1500), (22.1, -4500)):
        await gx.control(soc=soc)
        await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_battery_soc", str(soc)))
        assert hass.states.is_state(ACTION, "discharge")
        assert float(hass.states.get("sensor.victron_charge_control_target_setpoint").state) == target
        await eventually(lambda: writes[-1] == (RAM, target))
    assert [value for path, value in writes if path == RAM] == [-4500, -1500, -4500]


async def test_manual_permissions_pv_charge_and_consumer(gx, controller_hass, writes, slot_hour):
    hass = controller_hass
    hass.states.async_set("sensor.surplus", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.load", "1500", {"unit_of_measurement": "W"})
    await start(hass, gx, solar_surplus_entity="sensor.surplus", grid_consumer_entity="sensor.load")
    await switch(hass, "disable_discharge", True)
    await select_mode(hass, "manual")

    async def slot(action):
        await hass.services.async_call(
            DOMAIN, "set_hour_action", {"hour": slot_hour, "action": action}, blocking=True,
        )
        await eventually(lambda: hass.states.is_state(ACTION, action))

    await slot("charge")
    await wait_for_write(writes, RAM, 3000)
    await wait_for_write(writes, HOLD, 0)
    writes.clear()
    await switch(hass, "charge_allowed", False)
    await eventually(lambda: (RAM, 0) in writes)
    assert (HOLD, -1) not in writes
    await switch(hass, "charge_allowed", True)
    await eventually(lambda: (RAM, 3000) in writes)
    writes.clear()
    await slot("pv_charge")
    await wait_for_write(writes, HOLD, -1)
    await wait_for_write(writes, RAM, 0)
    await slot("discharge")
    await wait_for_write(writes, RAM, -4000)
    await switch(hass, "grid_consumer", True)
    await wait_for_write(writes, RAM, -3500)


async def test_off_tracks_meter_deltas_and_fixed_plan_until_auto(gx, controller_hass, writes, slot_hour):
    hass = controller_hass
    await start(hass, gx, import_price_formula="price + 10", export_price_formula="price / 2")
    baseline = hass.states.get("sensor.victron_charge_control_grid_energy_cost").attributes
    assert (baseline["last_grid_consumption_kwh"], baseline["last_grid_feed_in_kwh"]) == (100, 20)
    async with connection(gx, "meter-replay") as meter:
        for path, value in ((FORWARD, 101), (REVERSE, 21)):
            meter.publish(f"N/aabbccddeeff/{path}", json.dumps({"value": value}))
        await hass.services.async_call(DOMAIN, "add_fixed_plan", blocking=True)
        await hass.services.async_call(
            DOMAIN, "set_fixed_plan_hour",
            {"plan": 1, "hour": slot_hour, "action": "charge"}, blocking=True,
        )
        await hass.services.async_call(
            "select", "select_option",
            {"entity_id": "select.victron_charge_control_active_fixed_plan", "option": "1"},
            blocking=True,
        )
        await switch(hass, "disable_discharge", True)

        def totals():
            return tuple(
                float(hass.states.get(f"sensor.victron_charge_control_grid_energy_{key}").state)
                for key in ("cost", "revenue", "import", "export")
            )

        await eventually(lambda: totals() == pytest.approx((0.18, 0.04, 1, 1)))
        assert hass.states.is_state(MODE, "off")
        assert not any(path.startswith("W/") for _, path in traffic(gx))
    await select_mode(hass, "auto")
    await wait_for_write(writes, RAM, 3000)
    await wait_for_write(writes, HOLD, 0)


async def test_paired_feedback_then_phase_loss_pauses_grid_charge(gx, controller_hass, writes):
    hass = controller_hass
    # The first periodic GX poll can beat the explicit settled report. Give both
    # the same pair so an unrelated correction cannot restart settling.
    pair = {"battery": 2500, "grid": 3300}
    await gx.control(**pair)
    await start(hass, gx)
    await switch(hass, "disable_discharge", True)
    await switch(hass, "battery_power_control", True)
    await switch(hass, "measured_grid_import_limit", True)
    await select_mode(hass, "force_charge")
    await wait_for_write(writes, RAM, 3000)
    await wait_for_write(writes, HOLD, 0)
    await asyncio.sleep(5.1)
    await gx.control(**pair)
    await wait_for_write(writes, RAM, 3800)
    writes.clear()
    await gx.control(phase_loss=True)
    await wait_for_write(writes, RAM, 0)
    await eventually(lambda: hass.states.is_state(ACTION, "idle"))
    assert (HOLD, -1) not in writes
    assert hass.states.is_state(MODE, "force_charge")


async def test_export_price_outage_preserves_confirmed_restrictions(gx, controller_hass, writes):
    hass = controller_hass
    feed = "settings/0/Settings/CGwacs/MaxFeedInPower"
    dc_pv = "settings/0/Settings/CGwacs/OvervoltageFeedIn"
    status = "sensor.victron_charge_control_grid_feed_in_status"

    def export_price(value):
        hass.states.async_set("sensor.sell", value, {"unit_of_measurement": "ct/kWh"})

    export_price("5")
    await start(hass, gx, epex_export_entity="sensor.sell")
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": "number.victron_charge_control_reduced_max_grid_feed_in", "value": 400},
        blocking=True,
    )
    await switch(hass, "grid_feed_in_control", True)
    await switch(hass, "control_dc_coupled_feed_in", True)
    await select_mode(hass, "force_discharge")
    await wait_for_write(writes, feed, 5000)
    await wait_for_write(writes, dc_pv, 1)
    await wait_for_write(writes, RAM, -3000)

    export_price("-1")
    await wait_for_write(writes, feed, 400)
    await wait_for_write(writes, dc_pv, 0)
    await wait_for_write(writes, RAM, -400)
    writes.clear()

    # Import remains priced. The selected export source alone is unavailable.
    export_price("unavailable")
    await eventually(lambda: hass.states.is_state(status, "Price unavailable"))
    await wait_for_write(writes, RAM, -400)
    assert set(writes) == {(RAM, -400)}

    export_price("5")
    await wait_for_write(writes, feed, 5000)
    await wait_for_write(writes, dc_pv, 1)
    await wait_for_write(writes, RAM, -3000)
    await eventually(lambda: hass.states.is_state(status, "default"))


async def test_disabling_feed_in_control_leaves_reduced_gx_limit(gx, controller_hass, writes):
    hass = controller_hass
    feed = "settings/0/Settings/CGwacs/MaxFeedInPower"
    indicator = "sensor.victron_charge_control_grid_feed_in_status"
    await start(hass, gx)
    hass.states.async_set("sensor.epex_spot", "-1", {"unit_of_measurement": "ct/kWh"})
    await switch(hass, "grid_feed_in_control", True)
    await select_mode(hass, "force_discharge")
    await wait_for_write(writes, RAM, 0)
    assert (feed, 0) in writes
    assert hass.states.is_state(indicator, "reduced")
    await switch(hass, "grid_feed_in_control", False)
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    await eventually(lambda: hass.states.is_state(indicator, "default"))
    await select_mode(hass, "force_charge")
    await wait_for_write(writes, RAM, 3000)
    assert [value for path, value in writes if path == feed] == [0]
    assert (await gx_status(hass))["observed"]["feed_in"] == 0
