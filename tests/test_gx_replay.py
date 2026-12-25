"""Replay v2 user actions against an isolated GX through actual HA platforms."""

import asyncio
import json

import pytest
from homeassistant.config_entries import ConfigEntryState

from custom_components.victron_charge_control.const import DOMAIN
from dev.gx.tests.test_protocol import RAM, connection, eventually, traffic

from .test_gx_actions import OPTIMIZED
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry

HOLD = "hub4/0/Overrides/MaxDischargePower"
MODE = "select.victron_charge_control_control_mode"
ACTION = "sensor.victron_charge_control_desired_action"
BINDING = {
    "settings": "0", "hub4": "0", "meter": "30",
    "phase_count": "3", "grid_source": "phases", "recovery": False,
}
pytestmark = pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)


@pytest.fixture
async def writes(gx):
    """Observe every command including identical refreshes and unexpected targets."""
    records = []
    subscribed = asyncio.Event()
    loop = asyncio.get_running_loop()

    def record(client, userdata, message):
        path = message.topic.split("/", 2)[2]
        value = json.loads(message.payload)["value"]
        loop.call_soon_threadsafe(records.append, (path, value))

    async with connection(gx, "replay") as recorder:
        recorder.on_subscribe = lambda *_: loop.call_soon_threadsafe(subscribed.set)
        recorder.on_message = record
        recorder.subscribe("W/#")
        await asyncio.wait_for(subscribed.wait(), 2)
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


async def start(hass, gx, **options):
    hass.states.async_set("sensor.epex_spot", "8", {"unit_of_measurement": "ct/kWh"})
    entry = gx_entry(gx, binding=BINDING, epex_spot_entity="sensor.epex_spot", **options)
    await hass.config_entries.async_add(entry)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.is_state(MODE, "off")


async def test_force_charge_pauses_at_max_soc_without_releasing_hold(gx, controller_hass, writes):
    hass = controller_hass
    await start(hass, gx)
    await switch(hass, "disable_discharge", True)
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    await select_mode(hass, "force_charge")
    await eventually(lambda: (RAM, 3000) in writes and (HOLD, 0) in writes)
    assert hass.states.is_state(ACTION, "charge")

    before = len(writes)
    await gx.control(soc=95)
    await eventually(lambda: (RAM, 0) in writes[before:])
    await eventually(lambda: hass.states.is_state(ACTION, "idle"))
    assert (HOLD, -1) not in writes
    await select_mode(hass, "off")
    await eventually(lambda: (HOLD, -1) in writes)
