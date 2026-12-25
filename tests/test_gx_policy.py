"""Replay controller actions against an isolated GX writer."""

from custom_components.victron_charge_control.coordinator import VictronChargeControlCoordinator

from .conftest import MockConfigEntry, MockState


async def test_temporary_gx_cap_preserves_requested_power(mock_hass):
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
        gx.cap = 10000
        coord.gx_tick()
        await gx.control.flush()
        assert gx.writes[-1] == ("ram", 5000)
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
