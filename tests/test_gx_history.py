"""History and recovery across Home Assistant entry reloads."""

import asyncio
from pathlib import Path

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import storage
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError

from custom_components.victron_charge_control.const import DOMAIN, STORAGE_KEY_PREFIX
from custom_components.victron_charge_control.victron.runtime import prepare_replacement
from dev.gx.tests.test_protocol import RAM, eventually, traffic

from .test_gx_actions import OPTIMIZED, configured_entry, set_mode, status
from .test_gx_flow import controller_hass as controller_hass, gx as gx, gx_entry, connect_gx, finish_review
from .test_gx_replay import HOLD, writes as writes

TOTALS = "sensor.victron_charge_control_grid_energy_"
UNITS = {"unit_of_measurement": "kWh"}
TARGET = {"installation_id": "aabbccddeeff", "settings": "0", "hub4": "0"}


@pytest.fixture
def patch_store():
    """Use HA storage, including restoration across reloads."""


async def test_external_meter_replacement_rebases_only_changed_direction(gx, controller_hass):
    hass = controller_hass
    hass.states.async_set("sensor.spot", "0.25", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.old", "419", UNITS)
    hass.states.async_set("sensor.export", "100", UNITS)
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "meter": "none"},
        grid_consumption_entity="sensor.old", grid_feed_in_energy_entity="sensor.export",
        epex_spot_entity="sensor.spot",
    )
    await hass.config_entries.async_add(entry)
    hass.states.async_set("sensor.old", "420", UNITS)
    await eventually(lambda: hass.states.is_state(TOTALS + "import", "1.0"))
    assert hass.states.is_state(TOTALS + "cost", "0.25")
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "grid_consumption_entity": "sensor.new"}
    )
    hass.states.async_set("sensor.export", "102", UNITS)
    hass.states.async_set("sensor.new", "unavailable", UNITS)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.is_state(TOTALS + "export", "2.0")
    assert hass.states.is_state(TOTALS + "revenue", "0.5")
    for value in ("9000", "10000"):
        hass.states.async_set("sensor.new", value, {"unit_of_measurement": "Wh"})
        await hass.async_block_till_done()
        assert hass.states.get(TOTALS + "import").attributes["last_grid_consumption_kwh"] is None
        assert hass.states.is_state(TOTALS + "import", "1.0")
    hass.states.async_set("sensor.new", "9000", UNITS)
    await eventually(lambda: hass.states.get(TOTALS + "import").attributes["last_grid_consumption_kwh"] == 9000)
    assert hass.states.is_state(TOTALS + "import", "1.0")
    assert hass.states.is_state(TOTALS + "cost", "0.25")
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_set("sensor.new", "9001", UNITS)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.is_state(TOTALS + "import", "2.0")
    assert hass.states.is_state(TOTALS + "cost", "0.5")
    assert not any(path.startswith("W/") for _, path in traffic(gx))


async def test_invalid_export_does_not_establish_a_new_baseline(gx, controller_hass):
    hass = controller_hass
    hass.states.async_set("sensor.spot", "0.25", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.export", "-1", UNITS)
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "meter": "none"},
        grid_feed_in_energy_entity="sensor.export", epex_spot_entity="sensor.spot",
    )
    await hass.config_entries.async_add(entry)
    assert hass.states.get(TOTALS + "export").attributes["last_grid_feed_in_kwh"] is None
    hass.states.async_set("sensor.export", "9000", UNITS)
    await eventually(lambda: hass.states.get(TOTALS + "export").attributes["last_grid_feed_in_kwh"] == 9000)
    assert hass.states.is_state(TOTALS + "export", "0.0")


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: 0}}], indirect=True)
async def test_replacement_does_not_inherit_reviewed_obligations(gx, controller_hass, writes):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    await hass.config_entries.async_add(entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    old = {"installation_id": "112233445566", "settings": "0", "hub4": "0"}
    original = {**entry.data, "installation_id": old["installation_id"], "gx_control_initialized": True}
    new = dict(entry.data)
    hass.config_entries.async_update_entry(entry, data=original)
    previous = Store(hass, 1, f"{DOMAIN}.gx_control.{entry.entry_id}")
    state = {
        "reason": "Lost connection", "previous_mode": "manual", "conflict": False,
        "hold": True, "ram": 1000, "permanent": False, "feed_unverified": False,
        "recheck_ram": False, "confirmed_limit": 0,
    }
    await previous.async_save({"target": old, "state": {**state, "hold": "no"}})
    assert not await prepare_replacement(hass, entry, new, resolved=True)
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


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize(("soc", "expected"), [(93, "paused_by_max_soc"), (92, "awaiting_restart")])
async def test_off_waiting_for_resume_preserves_recovery_and_tariff_snapshot(gx, controller_hass, soc, expected):
    await gx.control(soc=soc)
    hass = controller_hass
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0"}, epex_spot_entity="sensor.spot",
        previous_mode="auto",
    )
    plan = Store(hass, 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    checkpoint = {
        "soc_recovery": "paused_by_max_soc",
        "auto_plan_tariffs": {"import": ["sensor.spot", ""], "export": ["sensor.spot", ""]},
        "charge_hours": [], "discharge_hours": [], "pv_charge_hours": [],
        "blocked_charging_hours": [1, 23], "blocked_discharging_hours": [0],
    }
    await plan.async_save(checkpoint)
    await hass.config_entries.async_add(entry)
    await hass.services.async_call(DOMAIN, "add_fixed_plan", blocking=True)
    assert await hass.config_entries.async_unload(entry.entry_id)
    saved = await plan.async_load()
    assert saved["fixed_plans"]
    assert {key: saved.get(key) for key in checkpoint} == {**checkpoint, "soc_recovery": expected}
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": OPTIMIZED}], indirect=True)
@pytest.mark.parametrize("version", [1, 2, None], ids=["invalid-v1", "invalid-v2", "truncated"])
async def test_corrupt_storage_blocks_control_and_default_overwrite_across_reload(gx, controller_hass, version):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    plan = Store(hass, version or 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    malformed = [{"discharge_release_entity": "number.unverified_old_override"}]
    await plan.async_save(malformed)
    if version is None:
        await hass.async_add_executor_job(Path(plan.path).write_text, '{"discharge_release_entity":')
    await hass.config_entries.async_add(entry)
    for _ in range(2):
        with pytest.raises(ServiceValidationError):
            await set_mode(hass, "manual")
        await hass.services.async_call(DOMAIN, "add_fixed_plan", blocking=True)
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert await plan.async_load() == (malformed if version else None)
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: 0}}], indirect=True)
async def test_interrupted_transfer_retries_without_early_or_duplicate_cleanup(
    gx, controller_hass, writes, monkeypatch,
):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    plan = Store(hass, 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    checkpoint = {
        "migration_hold": TARGET,
        "blocked_charging_hours": [0, 12, 23],
    }
    await plan.async_save(checkpoint)
    write = storage.write_utf8_file_atomic

    def disk_full(path, *args, **kwargs):
        if path == plan.path:
            raise WriteError("Disk full")
        return write(path, *args, **kwargs)

    with monkeypatch.context() as files:
        files.setattr(storage, "write_utf8_file_atomic", disk_full)
        await hass.config_entries.async_add(entry)
        with pytest.raises(ServiceValidationError):
            await set_mode(hass, "manual")
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await plan.async_load() == checkpoint
        assert writes == []
    assert await hass.config_entries.async_setup(entry.entry_id)
    await eventually(lambda: (HOLD, -1) in writes)
    await eventually(lambda: not entry.runtime_data.control.cleanup)
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert writes == [(HOLD, -1)]
    assert (await plan.async_load())["blocked_charging_hours"] == [0, 12, 23]


async def test_history_survives_a_reload_without_any_selected_meter(gx, controller_hass):
    hass = controller_hass
    hass.states.async_set("sensor.spot", "0.25", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.old", "419", UNITS)
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "meter": "none"},
        grid_consumption_entity="sensor.old", epex_spot_entity="sensor.spot",
    )
    await hass.config_entries.async_add(entry)
    hass.states.async_set("sensor.old", "420", UNITS)
    await eventually(lambda: hass.states.is_state(TOTALS + "import", "1.0"))
    original = entry.data
    hass.config_entries.async_update_entry(entry, data={**entry.data, "grid_consumption_entity": None})
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass.states.is_state(TOTALS + "import", "unavailable")
    hass.config_entries.async_update_entry(entry, data=dict(original))
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass.states.is_state(TOTALS + "import", "1.0")
    assert hass.states.is_state(TOTALS + "cost", "0.25")


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: 0}}], indirect=True)
async def test_schedule_generations_preserve_fixed_base_and_legacy_evidence_across_edits(
    gx, controller_hass, version,
):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    key = f"{STORAGE_KEY_PREFIX}.{entry.entry_id}"
    marker = "number.unverified_old_override"
    selection = "select.victron_charge_control_active_fixed_plan"
    day = "2099-01-08"
    hour = [[day, 1]] if version == 1 else [[f"{day}T01:00:00+00:00", f"{day}T02:00:00+00:00"]]
    solar = [[f"{day}T12:15:00+00:00", f"{day}T12:30:00+00:00"]]
    await Store(hass, version, key).async_save({
        "charge_hours": hour, "discharge_hours": [], "pv_charge_hours": solar,
        "fixed_plans": {"1": {"charge_hours": [1], "name": "Night"}},
        "active_fixed_plan": 1, "fixed_plan_applied": hour,
        "fixed_plan_base": [[], hour, solar], "discharge_release_entity": marker,
        "last_schedule_update": "2026-03-10T09:00:00+00:00",
    })
    await hass.config_entries.async_add(entry)
    assert hass.states.is_state(selection, "1")
    assert hass.states.is_state("sensor.victron_charge_control_charge_hours", f"{day}:1")
    assert hass.states.is_state("sensor.victron_charge_control_pv_charge_hours", f"{day}:12:15")
    assert hass.states.is_state("sensor.victron_charge_control_last_schedule_update", "2026-03-10T09:00:00+00:00")
    await asyncio.gather(*(
        hass.services.async_call(
            DOMAIN, f"set_blocked_{direction}_hours", {"hours": [value]}, blocking=True,
        )
        for direction, value in (("charging", 23), ("discharging", 0))
    ))
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass.states.is_state("sensor.victron_charge_control_blocked_charging_hours", "23")
    assert hass.states.is_state("sensor.victron_charge_control_blocked_discharging_hours", "0")
    await hass.services.async_call(
        "select", "select_option", {"entity_id": selection, "option": "off"}, blocking=True,
    )
    await eventually(lambda: hass.states.is_state("sensor.victron_charge_control_discharge_hours", f"{day}:1"))
    with pytest.raises(ServiceValidationError):
        await set_mode(hass, "manual")
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert (await Store(hass, 2, key).async_load())["discharge_release_entity"] == marker
    assert not any(path.startswith("W/") for _, path in traffic(gx))


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: -1}}], indirect=True)
async def test_verified_hold_already_released_before_reload_requires_no_write(gx, controller_hass):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    plan = Store(hass, 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    await plan.async_save({
        "migration_hold": TARGET,
    })
    await hass.config_entries.async_add(entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not any(path.startswith("W/") for _, path in traffic(gx))
    assert "migration_hold" not in await plan.async_load()


@pytest.mark.parametrize("gx", [{"reports": {
    **OPTIMIZED, "grid/30/Ac/Energy/Forward": 420, "grid/31/Ac/Energy/Forward": 9000,
}}], indirect=True)
async def test_last_report_before_unload_keeps_original_meter_identity(gx, controller_hass):
    hass = controller_hass
    hass.states.async_set("sensor.spot", "0.25", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.export", "10", UNITS)
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "meter": "30"},
        grid_feed_in_energy_entity="sensor.export", epex_spot_entity="sensor.spot",
    )
    await hass.config_entries.async_add(entry)
    assert hass.states.get(TOTALS + "import").attributes["last_grid_consumption_kwh"] == 420
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "binding": {**entry.data["binding"], "meter": "31"}},
    )
    hass.states.async_set("sensor.export", "11", UNITS)
    await eventually(lambda: hass.states.is_state(TOTALS + "export", "1.0"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert hass.states.get(TOTALS + "import").attributes["last_grid_consumption_kwh"] == 9000
    assert hass.states.is_state(TOTALS + "import", "0.0")
    assert hass.states.is_state(TOTALS + "export", "1.0")


@pytest.mark.parametrize("gx", [{"reports": {
    **OPTIMIZED, "settings/0/Settings/CGwacs/BatteryLife/MinimumSocLimit": 96,
}}], indirect=True)
async def test_max_soc_stop_while_awaiting_resume_survives_reload(gx, controller_hass, writes):
    hass = controller_hass
    hass.states.async_set("sensor.spot", "0.25", {"unit_of_measurement": "EUR/kWh"})
    entry = gx_entry(
        gx, binding={"settings": "0", "hub4": "0", "recovery": True},
        epex_spot_entity="sensor.spot", previous_mode="auto",
    )
    plan = Store(hass, 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    await plan.async_save({"soc_recovery": "active"})
    await hass.config_entries.async_add(entry)
    for value in (95, None, 94):
        await gx.control(lost_soc=value is None, **({"soc": value} if value is not None else {}))
        await eventually(lambda: entry.runtime_data.status.readings["soc"].value == value)
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert writes == []
    user = await hass.auth.async_create_user("Operator")
    await hass.services.async_call(
        DOMAIN, "set_gx_mode", {"mode": "force_charge"}, blocking=True, context=Context(user_id=user.id),
    )
    await eventually(lambda: any(path == RAM for path, _ in writes))
    await gx.control(soc=93)
    await eventually(lambda: entry.runtime_data.status.readings["soc"].value == 93)
    assert {value for path, value in writes if path == RAM} == {0}
    await set_mode(hass, "off")
    await eventually(lambda: not entry.runtime_data.control.cleanup)
    await gx.control(soc=92)
    await eventually(lambda: entry.runtime_data.status.readings["soc"].value == 92)
    await set_mode(hass, "force_charge")
    await eventually(lambda: (RAM, 3000) in writes)


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, HOLD: 0}}], indirect=True)
async def test_offline_replacement_requires_resolution_of_untransferred_hold(gx, controller_hass, writes):
    hass = controller_hass
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh"})
    old = {"installation_id": "112233445566", "settings": "7", "hub4": "3"}
    entry = gx_entry(
        gx, installation_id=old["installation_id"], binding={"settings": "7", "hub4": "3"},
        epex_spot_entity="sensor.epex_spot", previous_mode="auto",
    )
    plan = Store(hass, 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    checkpoint = {"migration_hold": old, "blocked_charging_hours": [1, 23]}
    await plan.async_save(checkpoint)
    await hass.config_entries.async_add(entry)
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
    flow_id = form["flow_id"]
    await connect_gx(hass, gx, flow_id, replace_gx=True)
    retry = await finish_review(hass, flow_id)
    assert retry["errors"] == {"base": "replacement_blocked"}
    assert entry.data["installation_id"] == old["installation_id"]
    assert await plan.async_load() == checkpoint
    saved = await manager.async_configure(flow_id, {"resolved": True})
    assert saved["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data["installation_id"] == TARGET["installation_id"]
    assert (await status(hass))["mode"] == "off"
    assert await hass.config_entries.async_reload(entry.entry_id)
    restored = await plan.async_load()
    assert "migration_hold" not in restored
    assert restored["blocked_charging_hours"] == [1, 23]
    assert writes == []


@pytest.mark.parametrize("gx", [{"reports": {**OPTIMIZED, "hub4/3/Overrides/Setpoint": None}}], indirect=True)
async def test_live_rebinding_waits_for_off_and_leaves_new_ram_untouched(gx, controller_hass, writes):
    hass = controller_hass
    entry = configured_entry(hass, gx)
    await hass.config_entries.async_add(entry)
    await set_mode(hass, "force_charge")
    await eventually(lambda: (RAM, 3000) in writes)
    manager = hass.config_entries.flow
    form = await manager.async_init(DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id})
    flow_id = form["flow_id"]
    assert (await manager.async_configure(flow_id, {}))["step_id"] == "review"
    blocked = await finish_review(hass, flow_id, {"hub4": "3"}, resolved=True)
    assert blocked["errors"] == {"base": "replacement_blocked"}
    assert entry.data["binding"]["hub4"] == "0"

    await set_mode(hass, "off")
    await eventually(lambda: (RAM, 0) in writes and not entry.runtime_data.control.cleanup)
    saved = await manager.async_configure(flow_id, {})
    assert saved["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data["binding"]["hub4"] == "3"
    assert (await status(hass))["mode"] == "off"
    assert all(not path.startswith("hub4/3/") for path, _ in writes)


@pytest.mark.parametrize("fault", ["control_version", "schedule_version", "legacy_marker", "missing_control"])
async def test_offline_replacement_requires_readable_scoped_evidence(controller_hass, gx, fault):
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    hass = controller_hass
    entry = configured_entry(hass, gx)
    await hass.config_entries.async_add(entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    control = Store(hass, 2 if fault == "control_version" else 1, f"{DOMAIN}.gx_control.{entry.entry_id}")
    plan = Store(hass, 3 if fault == "schedule_version" else 2, f"{STORAGE_KEY_PREFIX}.{entry.entry_id}")
    if fault == "missing_control":
        await control.async_remove()
    else:
        await control.async_save({"target": TARGET, "state": {}})
    marker = {"discharge_release_entity": "number.unverified"} if fault == "legacy_marker" else {}
    await plan.async_save(marker)
    replacement = {**entry.data, "installation_id": "112233445566"}
    assert not await prepare_replacement(hass, entry, replacement, resolved=True)
    assert "gx_control_epoch" not in replacement
    assert (await async_get_config_entry_diagnostics(hass, entry))["status"] is None
    assert await plan.async_load() == marker
    assert not any(path.startswith("W/") for _, path in traffic(gx))
