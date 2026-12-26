"""Charging through asynchronous meter, phase and battery reports."""

import pytest

from custom_components.victron_charge_control.const import MODE_FORCE_CHARGE, MODE_OFF
from custom_components.victron_charge_control.victron.metrics import ROLES

from .conftest import MOCK_CONFIG_DATA
from .test_battery_feedback import RAM, simulated_power_control


@pytest.fixture
async def phases(mock_hass, monkeypatch):
    binding = {"settings": "0", "hub4": "0", "grid_source": "phases", "phase_count": "3"}
    monkeypatch.setitem(MOCK_CONFIG_DATA, "binding", binding)
    async with simulated_power_control(mock_hass, MODE_OFF) as feedback:
        coord, _, clock, report, states, _ = feedback
        gx = coord.config_entry.runtime_data
        gx.sample(phases=3, L1=500, L2=500, L3=500)
        coord.charge_power = 5000
        coord.max_grid_setpoint = 8000
        coord.setpoint_deadband = 0
        coord.grid_import_limit_enabled = True
        coord.battery_power_control_enabled = True
        coord.control_mode = MODE_FORCE_CHARGE
        await coord.async_request_refresh()
        assert float(states[RAM].state) == 6500

        async def phase(role, watts):
            path = ROLES[role].path
            coord.gx_report(path, gx.reports.record(path, watts, gx.clock()))
            await gx.control.flush()

        yield coord, clock, phase, report, states


async def test_phase_burst_uses_one_total_even_with_interleaved_updates(phases):
    coord, clock, phase, report, states = phases
    await clock.advance(1)
    await phase("L1", 200)
    await clock.advance(0.01)
    report("0")
    await coord.async_request_refresh()
    assert coord.data.target_setpoint == 6500
    await phase("L3", 400)
    await clock.advance(0.01)
    await phase("L2", 900)
    assert float(states[RAM].state) == coord.data.target_setpoint == 6500
    assert ("ram", 6200) not in coord.config_entry.runtime_data.writes


async def test_partial_phase_timeout_and_immediate_protection(phases):
    coord, clock, phase, _, states = phases
    await clock.advance(1)
    await phase("L1", 400)
    await clock.advance(0.06)
    await phase("L1", 300)
    assert coord.data.target_setpoint == 6500
    await clock.advance(0.05)
    assert coord.data.target_setpoint == 6300
    await phase("L2", 14000)
    assert coord.data.desired_action == "idle"
    assert float(states[RAM].state) == 0
    await phase("L2", 500)
    await phase("L3", None)
    assert coord.grid_import_limit_status == "grid_meter_unavailable"
    await clock.advance(0.2)
    assert float(states[RAM].state) == 0


async def test_settled_pair_replaces_superseded_load_estimates(phases):
    coord, clock, phase, report, states = phases
    coord.setpoint_deadband = 500
    await clock.advance(5.1)
    await phase("L1", 2100)
    await phase("L2", 2200)
    await phase("L3", 2100)
    report("4500")
    await clock.drain()
    assert coord.battery_feedback_status == "active"
    assert float(states[RAM].state) == 6900
    await clock.advance(1)
    await phase("L1", 2090)
    await phase("L2", 2190)
    await phase("L3", 2090)
    # A 30 W load drop during ramp-up still leaves 1870 W of net load.
    assert coord.data.target_setpoint == 6870
    assert float(states[RAM].state) == 6900
    await clock.advance(1)
    await phase("L1", 2080)
    await phase("L2", 2180)
    await phase("L3", 2080)
    assert coord.data.target_setpoint == 6840
    assert float(states[RAM].state) == 6900


async def test_meter_noise_does_not_restart_settling_at_ram_refresh(phases):
    coord, clock, phase, report, states = phases
    coord.setpoint_deadband = 500
    await clock.advance(5.1)
    for key in ("L1", "L2", "L3"):
        await phase(key, 2100)
    report("4300")
    await clock.drain()
    assert float(states[RAM].state) == 7000
    await clock.advance(4.8)
    await phase("L1", 2400)
    await phase("L2", 2400)
    await phase("L3", 2250)
    assert coord.data.target_setpoint == 7050
    await clock.advance(0.7)
    assert coord.config_entry.runtime_data.writes[-2:] == [("ram", 7000), ("ram", 7000)]
    await phase("L1", 2350)
    await phase("L2", 2350)
    await phase("L3", 2300)
    report("4900")
    await clock.drain()
    assert coord.battery_feedback_status == "active"
    assert float(states[RAM].state) == 7100


@pytest.fixture
async def ramping_charge(phases):
    coord, clock, phase, report, states = phases
    coord.setpoint_deadband = 500
    await clock.advance(5.1)
    for key in ("L1", "L2", "L3"):
        await phase(key, 1700)
    report("3100")
    await clock.drain()
    assert float(states[RAM].state) == 7000
    for watts in (1690, 1680):
        await clock.advance(1)
        for key in ("L1", "L2", "L3"):
            await phase(key, watts)
    return phases


async def test_pair_keeps_plausible_load_while_inverter_is_still_ramping(ramping_charge):
    _, _, phase, _, states = ramping_charge
    assert float(states[RAM].state) == 7000
    await phase("L1", None)
    assert float(states[RAM].state) == 0


async def test_battery_between_phases_waits_for_complete_total(phases):
    coord, clock, phase, report, states = phases
    coord.setpoint_deadband = 500
    await clock.advance(5.1)
    for key in ("L1", "L2", "L3"):
        await phase(key, 2000)
    await clock.advance(1)
    await phase("L2", 2200)
    report("4400")
    await clock.drain()
    await phase("L1", 2100)
    await phase("L3", 2200)
    assert coord.battery_feedback_status == "active"
    assert float(states[RAM].state) == 7100


@pytest.mark.parametrize("interruption", ["timeout", "battery", "setting", "ceiling", "soc"])
async def test_protection_and_edits_override_temporary_compensation(ramping_charge, interruption):
    coord, clock, phase, report, states = ramping_charge
    if interruption == "timeout":
        await clock.advance(10)
        assert float(states[RAM].state) == 7000
        await clock.advance(0.01)
        await coord.config_entry.runtime_data.control.flush()
        assert float(states[RAM].state) == 5000  # No new reports or manual refresh.
        expected = 5000
    elif interruption == "battery":
        report("unavailable")
        expected = 5000
    elif interruption == "setting":
        coord.charge_power = 4800
        expected = 6740  # 4.8 kW plus at most 1940 W after the 60 W drop.
    elif interruption == "ceiling":
        coord.max_grid_setpoint = 6800
        expected = 6800
    else:
        await phase("L1", 1650)
        coord.max_soc = 50
        expected = 0
    await coord.async_request_refresh()
    assert float(states[RAM].state) == expected
