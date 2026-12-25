"""Rehearse release ZIPs against disposable HA Core installations and loopback GX.

Run python -m dev.gx.rehearse_upgrade from the repository with v2.5.0 fetched.
Each boot starts in a fresh interpreter, with the installed custom component
and no source checkout on its module search path. No user config directory
or external GX address is accepted.
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = "victron_charge_control"
COMPONENT = Path("custom_components") / DOMAIN
MODE = f"select.{DOMAIN}_control_mode"
PLAN = f"sensor.{DOMAIN}_charge_plan"
METERS = {"grid_consumption_entity": "sensor.import_kwh", "grid_feed_in_energy_entity": "sensor.export_kwh"}
PRICES = {"epex_spot_entity": "sensor.epex_spot"}
IMPORT = f"sensor.{DOMAIN}_grid_energy_import"
V2 = {"seed", "select_off", "backup", "rollback"}
RELEASE_VERSION = "3.0.0"


def meters(hass, imported, exported):
    units = {"unit_of_measurement": "kWh"}
    hass.states.async_set("sensor.import_kwh", str(imported), units)
    hass.states.async_set("sensor.export_kwh", str(exported), units)


async def verify_snapshot(hass, step):
    from homeassistant.helpers import entity_registry as er

    entry, = hass.config_entries.async_entries(DOMAIN)
    await wait_plan(hass, ["charge", "pv_charge"])
    assert hass.states.is_state(f"select.{DOMAIN}_active_fixed_plan", "1")
    assert entry.options["use_solcast_forecast"] is False
    totals = [float(hass.states.get(f"sensor.{DOMAIN}_grid_energy_{suffix}").state)
              for suffix in ("import", "export", "cost", "revenue")]
    assert totals == [2, 1, 0.1, 0.05], totals
    entities = {
        item.entity_id: [entry.entry_id, item.device_id, item.unique_id]
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }
    evidence = Path("../entities.json")
    if step == "seed":
        assert entities[MODE][1]
        evidence.write_text(json.dumps(entities))
        print(f"Recorded {len(entities)} legacy entity IDs", flush=True)
    else:
        for entity, expected in json.loads(evidence.read_text()).items():
            assert entities.get(entity) == expected, entity
    print(f"{step} verified Off, edited and fixed slots, totals {totals}", flush=True)


async def wait_plan(hass, expected):
    async with asyncio.timeout(10):
        while [p["action"] for p in hass.states.get(PLAN).attributes["plan"] if "price" in p] != expected:
            await asyncio.sleep(0.05)


async def seed(hass, slot):
    from homeassistant.config_entries import ConfigEntry

    entry = ConfigEntry(
        domain=DOMAIN, version=1, minor_version=2, source="user", unique_id=DOMAIN,
        title="Victron Charge Control", discovery_keys=MappingProxyType({}), subentries_data=None,
        options={"use_solcast_forecast": False},
        data={
            **PRICES, **METERS, "battery_soc_entity": "sensor.battery_soc",
            "grid_setpoint_entity": "number.grid_setpoint",
            "ac_grid_setpoint_entity": "number.ac_grid_setpoint",
            "max_grid_feed_in_entity": "number.max_grid_feed_in",
        },
    )
    await hass.config_entries.async_add(entry)
    assert entry.state.value == "loaded"
    await hass.async_block_till_done()
    await wait_plan(hass, ["idle", "idle"])
    meters(hass, 420, 100)
    for service, data in (
        ("set_slot_action", {"start_time": slot, "action": "charge"}),
        ("set_fixed_plan_hour", {"plan": 1, "hour": 11, "action": "pv_charge"}),
    ):
        await hass.services.async_call(DOMAIN, service, data, blocking=True)
    await select_option(hass, f"select.{DOMAIN}_active_fixed_plan", "1")
    await hass.async_block_till_done()


async def select_option(hass, entity_id, option):
    await hass.services.async_call(
        "select", "select_option", {"entity_id": entity_id, "option": option}, blocking=True,
    )
    assert hass.states.is_state(entity_id, option)


async def setup_gx(hass, step, gx):
    from homeassistant.components.repairs import repairs_flow_manager
    from tests.test_gx_flow import connect_gx

    manager = hass.config_entries.flow
    install = step == "install"
    if install:
        form = await manager.async_init(DOMAIN, context={"source": "user"})
        flow = form["flow_id"]
    else:
        entry, = hass.config_entries.async_entries(DOMAIN)
        repair = repairs_flow_manager(hass)
        form = await repair.async_init(DOMAIN, context={"issue_id": f"gx_migration_{entry.entry_id}"})
        result = await repair.async_configure(form["flow_id"], {})
        kind, flow = result["next_flow"]
        assert kind == "config_flow"
    review = await connect_gx(hass, gx, flow)
    assert review["step_id"] == "review"
    if step == "interrupt":
        manager.async_abort(flow)
        return
    assert (await manager.async_configure(flow, {}))["step_id"] == "prices"
    assert (await manager.async_configure(flow, PRICES.copy()))["step_id"] == "inputs"
    inputs = {} if install else {**METERS, "confirm_meters": True}
    assert (await manager.async_configure(flow, inputs))["step_id"] == "confirm"
    result = await manager.async_configure(flow, {})
    if install:
        assert result["type"] == "create_entry"
    else:
        assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()


async def request_restore(hass):
    """Change v3 data so merely downgrading could never pass the rollback check."""
    from homeassistant.components.backup import async_get_manager
    from homeassistant.core import CoreState

    meters(hass, 421, 100)
    await hass.services.async_call(DOMAIN, "clear_schedule", blocking=True)
    async with asyncio.timeout(10):
        while not hass.states.is_state(IMPORT, "3.0"):
            await asyncio.sleep(0.05)
    await verify_recorder(hass, changed=True)
    manager = async_get_manager(hass)
    backups, errors = await manager.async_get_backups()
    assert not errors
    backup, = backups.values()
    assert backup.database_included and backup.homeassistant_included
    agent, = manager.local_backup_agents
    await manager.async_restore_backup(
        backup.backup_id, agent_id=agent, password=None, restore_addons=None,
        restore_database=True, restore_folders=None, restore_homeassistant=True,
    )
    async with asyncio.timeout(30):
        while hass.state is not CoreState.stopped:
            await asyncio.sleep(0.05)


async def verify_recorder(hass, *, changed=False):
    """Verify history from the seed boot survives and post-upgrade data disappears."""
    from homeassistant.components.recorder import get_instance, history

    instance = get_instance(hass)
    await instance.async_block_till_done()
    records = await instance.async_add_executor_job(
        history.state_changes_during_period, hass, datetime.now(UTC) - timedelta(days=1), None, IMPORT,
    )
    values = {record.state for record in records[IMPORT]}
    assert "2.0" in values and ("3.0" in values) == changed, values


def loaded_off_entry(hass):
    entry, = hass.config_entries.async_entries(DOMAIN)
    assert entry.state.value == "loaded"
    assert hass.states.is_state(MODE, "off"), hass.states.get(MODE)
    return entry


async def rehearse_v2(hass, step, slot):
    for entity in ("number.grid_setpoint", "number.ac_grid_setpoint", "number.max_grid_feed_in"):
        assert hass.states.get(entity) is not None, entity
    if step == "seed":
        await seed(hass, slot)
    elif step == "select_off":
        assert hass.states.is_state(MODE, "force_charge")
        await select_option(hass, MODE, "off")
        print("Restored Force Charge and selected Off", flush=True)

    entry = loaded_off_entry(hass)
    assert entry.minor_version == 2 and "installation_id" not in entry.data
    await verify_snapshot(hass, step)
    if step == "seed":
        await select_option(hass, MODE, "force_charge")
    elif step in ("backup", "rollback"):
        await verify_recorder(hass)
        if step == "backup":
            await hass.services.async_call("backup", "create", blocking=True)


async def verify_build(hass, entry):
    """Check HA's diagnostic identity and fetch the registered card on loopback."""
    import aiohttp
    from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
    from custom_components.victron_charge_control.diagnostics import async_get_config_entry_diagnostics

    report = await async_get_config_entry_diagnostics(hass, entry)
    build = report["build"]
    expected = json.loads(await hass.async_add_executor_job((COMPONENT / "build.json").read_bytes))
    assert build["version"] == RELEASE_VERSION
    assert (build["tag"], build["commit"]) == (expected["tag"], expected["commit"]), build
    name = "victron-charge-controller-card.js"
    card = await hass.async_add_executor_job((COMPONENT / "static" / name).read_bytes)
    url = f"/api/{DOMAIN}/{name}?v={hashlib.sha256(card).hexdigest()[:12]}"
    assert url in hass.data[DATA_EXTRA_MODULE_URL].urls, url
    async with aiohttp.ClientSession(raise_for_status=True) as session:
        async with session.get(f"http://127.0.0.1:{hass.http.server_port}{url}", allow_redirects=False) as response:
            assert await response.read() == card
    print(f"Verified HA diagnostics {build} and card {url}", flush=True)


async def rehearse_gx(hass, step):
    if step != "restore":
        await setup_gx(hass, step, SimpleNamespace(**json.load(sys.stdin)))

    entry = loaded_off_entry(hass)
    if step == "interrupt":
        assert entry.data["migration_pending"]
    else:
        assert entry.data["installation_id"] == "aabbccddeeff"
        assert not entry.data.get("migration_pending")
    if step in ("install", "migrate"):
        await verify_build(hass, entry)
    if step != "install":
        await verify_snapshot(hass, step)
    if step == "restore":
        await request_restore(hass)


async def boot(step):
    from homeassistant import auth, bootstrap, loader
    from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
    from homeassistant.config_entries import ConfigEntries
    from homeassistant.core import CoreState, HomeAssistant
    from homeassistant.helpers import recorder
    from homeassistant.setup import async_setup_component

    config = Path.cwd()
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    assert manifest["version"] == ("2.5.0" if step in V2 else RELEASE_VERSION)
    hass = HomeAssistant(str(config))
    hass.config.skip_pip = True
    # Capture registered URLs on headless HA and avoid duplicate routes on stock v2.
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda *_: None, [])
    loader.async_setup(hass)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = {
        **json.loads((config / "configuration.yaml").read_text()),
        "http": {"server_host": "127.0.0.1", "server_port": port},
        "recorder": {}, "backup": {}, "repairs": {},
    }
    tomorrow = datetime.fromisoformat(Path("../tomorrow").read_text())
    periods = [{"start_time": (tomorrow + timedelta(hours=i)).isoformat(), "price_ct_per_kwh": price}
               for i, price in enumerate((5, 15))]
    hass.states.async_set("sensor.epex_spot", "5", {"unit_of_measurement": "ct/kWh", "data": periods})
    if step in V2:
        hass.states.async_set("sensor.battery_soc", "65")
    imported, exported = (418, 99) if step == "seed" else (420, 100)
    meters(hass, imported, exported)
    try:
        hass.config_entries = ConfigEntries(hass, settings)
        await loader.async_get_custom_components(hass)
        assert await bootstrap.async_load_base_functionality(hass)
        hass.auth = await auth.auth_manager_from_config(hass, [], [])
        recorder.async_initialize_recorder(hass)
        for domain in ("http", "homeassistant", "recorder", "backup", "repairs", "template"):
            assert await async_setup_component(hass, domain, settings)
        await hass.async_block_till_done()
        if hass.config_entries.async_entries(DOMAIN):
            entry, = hass.config_entries.async_entries(DOMAIN)
            assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_start()
        if step in V2:
            await rehearse_v2(hass, step, periods[0]["start_time"])
        else:
            await rehearse_gx(hass, step)
    finally:
        if hass.state is not CoreState.stopped:
            for entry in hass.config_entries.async_entries(DOMAIN):
                if entry.state.value == "loaded":
                    assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_stop(force=True)


async def launch(config, step, gx=None):
    print(step, flush=True)
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-B", "-c",
        "import asyncio, sys; from dev.gx.rehearse_upgrade import boot; asyncio.run(boot(sys.argv[1]))",
        step, cwd=config, env={**os.environ, "PYTHONPATH": str(config.parent)}, stdin=asyncio.subprocess.PIPE,
    )
    credentials = {"username": gx.username, "password": gx.password, "port": gx.port} if gx else {}
    try:
        async with asyncio.timeout(90):
            await process.communicate(json.dumps(credentials).encode())
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    assert process.returncode == 0, step


def release_archives(root, args):
    """Prepare local ZIPs or verify a private copy of the exact download before any boot."""
    tags = (args.tag,) if args.archive else (f"v{RELEASE_VERSION}-rc.0", f"v{RELEASE_VERSION}")
    archives = {}
    for tag in tags:
        archive = root / f"{tag}.zip"
        command = [
            sys.executable, ".github/scripts/package_release.py", "--tag", tag,
            "--archive", str(archive), "--repository-root", str(args.repository_root),
        ]
        if args.archive:
            shutil.copyfile(args.archive, archive)
            command.append("--verify-only")
        subprocess.run(command, check=True, cwd=ROOT)
        archives[tag] = archive
    return archives


async def main(args):
    from homeassistant.backup_restore import restore_backup
    from dev.gx.lab import simulator
    from dev.gx.tests.test_protocol import traffic
    from tests.test_gx_actions import OPTIMIZED

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        archives = release_archives(root, args)
        tomorrow = (datetime.now(UTC) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        (root / "tomorrow").write_text(tomorrow.isoformat())
        for directory in ("dev", "tests"):
            (root / directory).symlink_to(ROOT / directory, target_is_directory=True)
        config = root / "config"
        config.mkdir()
        # These no-op template numbers are v2 dependencies restored by HA itself.
        numbers = [
            {"name": name, "state": state, "set_value": [], "max": 10000}
            for name, state in (("grid_setpoint", 0), ("ac_grid_setpoint", 0), ("max_grid_feed_in", 5000))
        ]
        (config / "configuration.yaml").write_text(json.dumps({"template": [{"number": numbers}]}))
        source = subprocess.check_output(["git", "archive", "--format=zip", "v2.5.0", str(COMPONENT)], cwd=ROOT)
        with ZipFile(BytesIO(source)) as archive:
            archive.extractall(config)
        await launch(config, "seed")
        await launch(config, "select_off")
        # A backup taken before a clean v2 restart may still restore Force Charge.
        await launch(config, "backup")
        for tag, archive in archives.items():
            clean = root / tag
            clean.mkdir()
            (clean / "configuration.yaml").write_text("{}")
            shutil.rmtree(config / COMPONENT)
            with ZipFile(archive) as release:
                for target in (clean, config):
                    release.extractall(target / COMPONENT)
            async with simulator(reports=OPTIMIZED) as gx:
                for step in ("install", "interrupt", "migrate", "restore"):
                    gx.trace.clear()
                    await launch(clean if step == "install" else config, step, gx)
                    topics = [path for _, path in traffic(gx)]
                    assert any(path.startswith("R/") for path in topics)
                    assert not any(path.startswith("W/") for path in topics)
                print(f"{tag} verified read traffic and no writes", flush=True)
            assert restore_backup(str(config))
            await launch(config, "rollback")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Rehearsal requires Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Rehearse just this existing ZIP")
    parser.add_argument("--tag", help="Exact expected release tag for --archive")
    parser.add_argument("--repository-root", type=Path, default=ROOT, help="Checkout of the release commit")
    args = parser.parse_args()
    if (args.archive is None) != (args.tag is None):
        parser.error("--archive and --tag must be supplied together")
    if args.tag is not None and not re.fullmatch(rf"v{re.escape(RELEASE_VERSION)}(?:-rc\.[0-9]+)?", args.tag):
        parser.error(f"Expected v{RELEASE_VERSION} or a v{RELEASE_VERSION}-rc.N tag")
    asyncio.run(main(args))
