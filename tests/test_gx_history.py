"""History and recovery across Home Assistant entry reloads."""

import pytest
from homeassistant.helpers.storage import Store
from homeassistant.exceptions import ServiceValidationError

from custom_components.victron_charge_control.const import STORAGE_KEY_PREFIX

from dev.gx.tests.test_protocol import eventually, traffic

from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry


@pytest.fixture
def patch_store():
    """Use HA storage, including restoration across reloads."""


async def test_external_meter_replacement_rebases_only_changed_direction(gx, controller_hass):
    hass = controller_hass
    units = {"unit_of_measurement": "kWh"}
    totals = "sensor.victron_charge_control_grid_energy_"
    hass.states.async_set("sensor.spot", "0.25", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.old", "419", units)
    hass.states.async_set("sensor.export", "100", units)
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "meter": "none"},
        grid_consumption_entity="sensor.old", grid_feed_in_energy_entity="sensor.export",
        epex_spot_entity="sensor.spot",
    )
    await hass.config_entries.async_add(entry)
    hass.states.async_set("sensor.old", "420", units)
    await eventually(lambda: hass.states.is_state(totals + "import", "1.0"))
    assert hass.states.is_state(totals + "cost", "0.25")
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "grid_consumption_entity": "sensor.new"}
    )
    hass.states.async_set("sensor.export", "102", units)
    hass.states.async_set("sensor.new", "unavailable", units)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.is_state(totals + "export", "2.0")
    assert hass.states.is_state(totals + "revenue", "0.5")
    hass.states.async_set("sensor.new", "9000", units)
    await eventually(lambda: hass.states.get(totals + "import").attributes["last_grid_consumption_kwh"] == 9000)
    assert hass.states.is_state(totals + "import", "1.0")
    assert hass.states.is_state(totals + "cost", "0.25")
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_set("sensor.new", "9001", units)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.is_state(totals + "import", "2.0")
    assert hass.states.is_state(totals + "cost", "0.5")
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def test_invalid_export_does_not_establish_a_new_baseline(gx, controller_hass):
    hass = controller_hass
    units = {"unit_of_measurement": "kWh"}
    totals = "sensor.victron_charge_control_grid_energy_"
    hass.states.async_set("sensor.spot", "0.25", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.export", "-1", units)
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "meter": "none"},
        grid_feed_in_energy_entity="sensor.export", epex_spot_entity="sensor.spot",
    )
    await hass.config_entries.async_add(entry)
    assert hass.states.get(totals + "export").attributes["last_grid_feed_in_kwh"] is None
    hass.states.async_set("sensor.export", "9000", units)
    await eventually(lambda: hass.states.get(totals + "export").attributes["last_grid_feed_in_kwh"] == 9000)
    assert hass.states.is_state(totals + "export", "0.0")


from .test_gx_actions import OPTIMIZED, configured_entry, set_mode, status
from .test_gx_replay import HOLD, writes as writes


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: 0}}], indirect=True)
async def test_reviewed_hold_survives_restart_until_verified_release(gx, controller_hass, writes):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    plan = Store(hass, 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    await plan.async_save({
        "migration_hold": {"installation_id": "aabbccddeeff", "settings": "0", "hub4": "0"},
    })
    await hass.config_entries.async_add(entry)
    await eventually(lambda: (HOLD, -1) in writes)
    await eventually(lambda: not entry.runtime_data.control.cleanup)
    assert (await status(hass))["mode"] == "off"
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert writes == [(HOLD, -1)]
    assert "migration_hold" not in await plan.async_load()


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: 0}}], indirect=True)
async def test_replacement_does_not_inherit_reviewed_obligations(gx, controller_hass, writes):
    from custom_components.victron_charge_control.victron.runtime import prepare_replacement

    hass = controller_hass
    entry = configured_entry(hass, gx)
    await hass.config_entries.async_add(entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    old = {"installation_id": "112233445566", "settings": "0", "hub4": "0"}
    original = {**entry.data, "installation_id": old["installation_id"], "gx_control_initialized": True}
    new = dict(entry.data)
    hass.config_entries.async_update_entry(entry, data=original)
    previous = Store(hass, 1, f"victron_charge_control.gx_control.{entry.entry_id}")
    state = {
        "reason": "Lost connection", "previous_mode": "manual", "conflict": False,
        "hold": True, "ram": 1000, "permanent": False, "feed_unverified": False,
        "recheck_ram": False, "confirmed_limit": 0,
    }
    await previous.async_save({"target": old, "state": state})
    assert not await prepare_replacement(hass, entry, new, resolved=False)
    assert await prepare_replacement(hass, entry, new, resolved=True)
    hass.config_entries.async_update_entry(entry, data=new)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert (await status(hass))["mode"] == "off"
    assert not (await status(hass))["cleanup"]
    assert not (await status(hass))["latched"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert writes == []
