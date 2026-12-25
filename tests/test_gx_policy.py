"""Replay controller actions against an isolated GX writer."""

import pytest

from custom_components.victron_charge_control.coordinator import VictronChargeControlCoordinator

from .conftest import MockConfigEntry, MockState
from .test_tariffs import start_hass as start_hass


@pytest.mark.parametrize("connected", [True, False])
async def test_temporary_gx_cap_preserves_requested_power(mock_hass, connected):
    states = {"sensor.epex_spot": MockState("5", {"unit_of_measurement": "ct/kWh"})}
    mock_hass.states.get.side_effect = states.get
    entry = MockConfigEntry(data={
        "binding": {"settings": "0", "hub4": "0"},
        "epex_spot_entity": "sensor.epex_spot",
    })
    coord = VictronChargeControlCoordinator(mock_hass, entry)
    coord.async_request_refresh = coord.async_refresh
    gx = entry.runtime_data
    gx.cap = 3000
    coord.charge_power = 5000
    await coord.async_setup()
    try:
        await coord.async_set_mode("force_charge")
        assert gx.writes == [("ram", 3000)]
        assert coord.charge_power == 5000
        gx.step = 50
        gx.cap = 3062
        coord.gx_tick()
        await gx.control.flush()
        assert gx.writes[-1] == ("ram", 3050)
        if not connected:
            gx.generation = None
        gx.cap = 10000
        coord.gx_tick()
        await gx.control.flush()
        if connected:
            assert gx.writes[-1] == ("ram", 5000)
        else:
            assert gx.control.latched
            assert ("ram", 5000) not in gx.writes
        assert not mock_hass.services.async_call.called
    finally:
        await coord.async_shutdown()


async def test_partial_setup_cannot_dispatch_or_consume_cleanup():
    from custom_components.victron_charge_control.victron.control import Control, Targets
    from .test_gx_control import GX

    gx = GX()
    first = gx.control()
    assert first.select("manual", Targets(ram=1000, hold=True))
    await first.flush()
    gx.writes.clear()
    gx.sample(hold=0, ram=1000)
    blocked = Control(gx, gx.saved, gx.save, lambda: None, configured=False, clock=gx.clock)
    assert not blocked.select("force_charge", Targets(ram=3000))
    blocked.tick()
    assert blocked.blocker and blocked.cleanup
    assert gx.writes == []


async def test_export_price_outage_cannot_relax_a_confirmed_clamp(mock_hass):
    states = {
        "sensor.epex_spot": MockState("-1", {"unit_of_measurement": "ct/kWh"}),
        "number.max_grid_feed_in": MockState("5000"),
        "switch.dc_pv_feed_in": MockState("on"),
    }
    mock_hass.states.get.side_effect = states.get
    entry = MockConfigEntry()
    coord = VictronChargeControlCoordinator(mock_hass, entry)
    coord.async_request_refresh = coord.async_refresh
    gx = entry.runtime_data
    coord.grid_feed_in_control_enabled = coord.control_dc_coupled_feed_in = True
    coord.reduced_max_grid_feed_in = 400
    await coord.async_setup()
    try:
        await coord.async_set_mode("force_discharge")
        await coord.async_refresh()
        assert ("feed_in", 400) in gx.writes
        assert ("dc_pv", 0) in gx.writes
        assert ("ram", -400) in gx.writes
        gx.writes.clear()
        states["sensor.epex_spot"] = MockState("unavailable")
        gx.now += 5
        await coord.async_refresh()
        assert coord.data.grid_feed_in_price_unavailable
        assert gx.writes == [("ram", -400)]
        states["number.max_grid_feed_in"] = MockState("5000")
        gx.now += 5
        await coord.async_refresh()
        assert gx.writes[-1] == ("ram", -400)
        states["number.max_grid_feed_in"] = MockState("unavailable")
        await coord.async_refresh()
        assert gx.writes[-1] == ("ram", 0)
        assert all(role == "ram" for role, _ in gx.writes)
        states["number.max_grid_feed_in"] = MockState("400")
        states["sensor.epex_spot"] = MockState("10", {"unit_of_measurement": "ct/kWh"})
        await coord.async_refresh()
        await coord.async_refresh()
        assert ("feed_in", 5000) in gx.writes
        assert ("dc_pv", 1) in gx.writes
        assert gx.writes[-1] == ("ram", -3000)
    finally:
        await coord.async_shutdown()


@pytest.mark.parametrize("new_session", [False, True])
async def test_maximum_crossing_during_setup_belongs_to_its_session(start_hass, monkeypatch, new_session):
    from .policy_gx import PolicyGX
    from .test_tariffs import select_mode

    monkeypatch.setattr(PolicyGX, "startup_peak", 95)
    monkeypatch.setattr(PolicyGX, "restart_after_peak", new_session)
    async with start_hass(0, 0, "8", extra_states={"sensor.battery_soc": ("94", {})}) as (hass, coord):
        await select_mode(hass, "force_charge")
        await coord.async_refresh()
        expected = 3000 if new_session else 0
        assert float(hass.states.get("number.ac_grid_setpoint").state) == expected
        assert hass.states.get("sensor.victron_charge_control_desired_action").state == (
            "charge" if new_session else "idle"
        )
