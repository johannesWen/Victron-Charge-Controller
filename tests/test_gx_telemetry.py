"""Read-only GX observations exposed through Home Assistant."""

import asyncio
from datetime import UTC, datetime

import pytest
from homeassistant.helpers import entity_registry as er

from dev.gx.tests.test_protocol import drop, eventually, traffic, writer_id

from .test_gx_actions import MODE, OPTIMIZED, set_mode
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry


SENSOR = "sensor.victron_charge_control_"
REPORTS = {
    **OPTIMIZED,
    "settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit": 17,
    "system/0/Control/ActiveSocLimit": 33,
}


async def load_controller(hass, gx, **data):
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    entry = gx_entry(
        gx, epex_spot_entity="sensor.epex_spot",
        binding={"settings": "0", "hub4": "0", "grid_source": "phases", "phase_count": "3"},
        **data,
    )
    await hass.config_entries.async_add(entry)
    assert hass.states.is_state(MODE, "off")
    return entry


@pytest.mark.parametrize("gx", [{"reports": REPORTS}], indirect=True)
async def test_off_shows_signed_measurements_and_distinct_gx_limits(gx, controller_hass):
    hass = controller_hass
    await load_controller(hass, gx)
    registry = er.async_get(hass)
    device_id = registry.async_get(MODE).device_id
    for name, value, unit in (
        ("battery_soc", 65, "%"), ("battery_power", 0, "W"), ("grid_power", 300, "W"),
        ("configured_minimum_soc", 17, "%"), ("active_soc_limit", 33, "%"),
    ):
        entity = SENSOR + name
        assert registry.async_get(entity).device_id == device_id
        state = hass.states.get(entity)
        assert float(state.state) == value
        assert state.attributes["unit_of_measurement"] == unit
    await gx.control(battery=-50, grid=-150, soc=64)
    await eventually(lambda: hass.states.is_state(SENSOR + "battery_soc", "64"))
    await eventually(lambda: float(hass.states.get(SENSOR + "battery_power").state) == -50)
    await eventually(lambda: float(hass.states.get(SENSOR + "grid_power").state) == -150)
    await gx.control(phase_loss=True)
    await eventually(lambda: hass.states.is_state(SENSOR + "grid_power", "unavailable"))
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": REPORTS}], indirect=True)
async def test_observed_targets_follow_readback_and_inactive_ram_is_not_zero(gx, controller_hass):
    hass = controller_hass
    await load_controller(hass, gx)
    permanent = SENSOR + "observed_permanent_setpoint"
    ram = SENSOR + "observed_ram_setpoint"
    assert hass.states.is_state(permanent, "50")
    assert hass.states.is_state(ram, "unknown")
    assert hass.states.get(ram).attributes["observation_state"] == "inactive"
    await set_mode(hass, "manual")
    await eventually(lambda: hass.states.is_state(ram, "0"))
    assert hass.states.get(ram).attributes["observation_state"] == "valid"
    assert hass.states.is_state(permanent, "0")
    assert hass.states.get(permanent).attributes["unit_of_measurement"] == "W"
    await set_mode(hass, "off")
    await gx.control(restart=True)
    await eventually(lambda: hass.states.is_state(ram, "unknown"))
    assert hass.states.get(ram).attributes["observation_state"] == "inactive"


@pytest.mark.parametrize("channel", ["observer", "hub"])
async def test_connection_requires_both_channels_even_in_off(gx, controller_hass, channel):
    hass = controller_hass
    await load_controller(hass, gx)
    entity = "binary_sensor.victron_charge_control_gx_connection"
    assert hass.states.is_state(entity, "on")
    assert hass.states.get(entity).attributes["device_class"] == "connectivity"
    [observer] = {sender for sender, _ in traffic(gx) if sender.startswith("vcc-")}
    await drop(gx, observer if channel == "observer" else writer_id(gx))
    await eventually(lambda: hass.states.is_state(entity, "off"))
    assert hass.states.is_state(SENSOR + "battery_soc", "unavailable")
    assert hass.states.is_state(SENSOR + "observed_ram_setpoint", "unavailable")
    await eventually(lambda: hass.states.is_state(entity, "on"))
    assert hass.states.is_state(SENSOR + "battery_soc", "65")
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def test_optional_gx_diagnostics_are_disabled_by_default(gx, controller_hass):
    hass = controller_hass
    await load_controller(hass, gx)
    registry = er.async_get(hass)
    for name in ("observed_maximum_feed_in", "observed_discharge_hold"):
        entity = SENSOR + name
        assert registry.async_get(entity).disabled_by == er.RegistryEntryDisabler.INTEGRATION
        assert registry.async_get(entity).entity_category == "diagnostic"
        assert hass.states.get(entity) is None


async def test_last_successful_contact_is_retained_during_outage(gx, controller_hass):
    hass = controller_hass
    before = datetime.now(UTC).replace(microsecond=0)
    await load_controller(hass, gx)
    entity = SENSOR + "last_gx_communication"
    initial = hass.states.get(entity)
    assert initial.attributes["device_class"] == "timestamp"
    assert before <= datetime.fromisoformat(initial.state) <= datetime.now(UTC)
    # Home Assistant renders timestamps to whole seconds.
    await eventually(lambda: datetime.now(UTC).replace(microsecond=0) > datetime.fromisoformat(initial.state))
    for watts in (122, 123, 124):
        await gx.control(battery=watts)
        async with asyncio.timeout(2):
            await eventually(lambda: hass.states.is_state(SENSOR + "battery_power", str(watts)))
    final = hass.states.get(entity).state
    assert datetime.fromisoformat(final) > datetime.fromisoformat(initial.state)
    await gx.control(mqtt_outage=True)
    await eventually(lambda: hass.states.is_state(SENSOR + "battery_soc", "unavailable"))
    assert hass.states.is_state(entity, final)
