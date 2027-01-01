"""Read-only controller connection over real loopback MQTT sockets."""

import asyncio
import json
import logging
import secrets
import time

import pytest

from victron.client import GXClient, IdentityError, UnsupportedFirmware
from victron.trust import AuthenticationError, TrustError

from dev.gx.lab import fingerprint, simulator
from dev.gx.tests.test_protocol import SOC, connection, drop, eventually, traffic, writer_id


def settings(lab):
    return {
        "host": "127.0.0.1",
        "port": lab.port,
        "security": "password",
        "username": lab.username,
        "password": lab.password,
        "mqtt_pin": fingerprint(lab.mqtt_tls),
    }


async def test_read_only_connection_requires_full_refresh():
    async with simulator() as lab:
        client = GXClient(settings(lab))
        try:
            identity = await client.start()
            assert identity.installation_id == "aabbccddeeff"
            assert identity.firmware == "v3.85"
            assert client.snapshot[SOC] == 65
        finally:
            await client.stop()
        assert client.snapshot is None
        assert not any(path.startswith("W/") for _, path in traffic(lab))


@pytest.mark.parametrize(("firmware", "security", "supported"), [
    ("v3.49", "password", False),
    ("v3.50", "password", True),
    ("v3.79", "pair", False),
    ("v3.80", "pair", True),
    ("unknown", "password", False),
])
async def test_firmware_and_pairing_boundaries(firmware, security, supported):
    async with simulator() as lab:
        await lab.control(firmware=firmware)
        client = GXClient({**settings(lab), "security": security})
        try:
            if supported:
                assert (await client.start()).firmware == firmware
            else:
                with pytest.raises(UnsupportedFirmware):
                    await client.start()
                assert client.snapshot is None
        finally:
            await client.stop()


@pytest.mark.parametrize("ambiguous", [False, True])
async def test_reject_replacement_or_multiple_installations(ambiguous):
    async with simulator() as lab:
        data = settings(lab)
        other = "112233445566"
        if ambiguous:
            async with connection(lab, "other-gx") as gx:
                gx.publish(
                    f"N/{other}/system/0/Serial", json.dumps({"value": other}), retain=True
                )
        else:
            data["installation_id"] = other
        client = GXClient(data)
        try:
            with pytest.raises(IdentityError):
                await client.start()
            assert client.snapshot is None
        finally:
            await client.stop()


async def test_mqtt_logs_exclude_credentials(caplog):
    caplog.set_level(logging.DEBUG, logger="victron_mqtt")
    async with simulator() as lab:
        client = GXClient(settings(lab))
        try:
            await client.start()
        finally:
            await client.stop()
        assert lab.username not in caplog.text
        assert lab.password not in caplog.text


@pytest.mark.parametrize(("changes", "error"), [
    ({"mqtt_pin": "0" * 64}, TrustError),
    ({"security": "plaintext"}, AuthenticationError),
    ({"password": "revoked"}, AuthenticationError),
])
async def test_no_downgrade_or_credentials_over_plaintext(changes, error):
    async with simulator() as lab:
        client = GXClient({**settings(lab), **changes})
        try:
            async with asyncio.timeout(3):
                with pytest.raises(error):
                    await client.start()
            assert client.snapshot is None
            # The only successful login belongs to the emulator itself.
            assert sum("New client connected" in line for line in lab.trace) == 1
        finally:
            await client.stop()


def reader_id(lab):
    [reader] = {
        line.split()[3] for line in lab.trace
        if line.startswith("Received SUBSCRIBE from vcc-")
    }
    return reader


@pytest.mark.parametrize("channel", [writer_id, reader_id])
async def test_loss_of_either_channel_requires_a_new_snapshot(channel):
    async with simulator() as lab:
        client = GXClient(settings(lab))
        try:
            await client.start()
            assert client.snapshot[SOC] == 65
            await drop(lab, channel(lab))
            await eventually(lambda: client.snapshot is None)
            await lab.control(soc=78)
            await eventually(lambda: client.snapshot is not None)
            assert client.snapshot[SOC] == 78
        finally:
            await client.stop()
        assert client.snapshot is None
        assert not any(path.startswith("W/") for _, path in traffic(lab))


@pytest.mark.parametrize("rotate", [True, False])
async def test_auth_failure_during_reconnect_requires_reauth(rotate):
    async with simulator() as lab:
        reauth = asyncio.Event()
        client = GXClient(settings(lab), on_auth_failed=reauth.set)
        try:
            await client.start()
            if rotate:
                lab.mqtt_tls = await lab.rotate_mqtt_certificate()
            else:
                lab.password = secrets.token_urlsafe()
            await lab.control(mqtt_outage=True)
            await eventually(lambda: client.snapshot is None)
            await lab.control(mqtt_outage=False)
            await eventually(reauth.is_set)
            assert client.snapshot is None
            assert sum("New client connected" in line for line in lab.trace) == 4
        finally:
            await client.stop()


async def test_unload_closes_both_clients_and_cancels_reconnect():
    async with simulator() as lab:
        client = GXClient(settings(lab))
        await client.start()
        ids = reader_id(lab), writer_id(lab)
        await client.stop()
        for client_id in ids:
            await eventually(lambda: f"Client {client_id} disconnected." in lab.trace)

        # A second load stopped during reconnect must leave no active retry.
        await client.start()
        await lab.control(mqtt_outage=True)
        await eventually(lambda: client.snapshot is None)
        await client.stop()
        await lab.control(mqtt_outage=False, soc=81)
        await asyncio.sleep(1.5)
        assert client.snapshot is None
        assert sum("New client connected" in line for line in lab.trace) == 6
        assert not any(path.startswith("W/") for _, path in traffic(lab))


async def test_retained_sensor_is_not_fresh_data_on_reconnect():
    async with simulator() as lab:
        paths = []
        client = GXClient(settings(lab), on_report=lambda path, reading: paths.append(path))
        try:
            await client.start()
            await lab.control(lost_soc=True)
            async with connection(lab, "stale") as publisher:
                publisher.publish(f"N/aabbccddeeff/{SOC}", '{"value": 44}', retain=True)
            await drop(lab, reader_id(lab))
            await eventually(lambda: client.snapshot is None)
            paths.clear()
            await eventually(lambda: client.snapshot is not None)
            assert SOC not in paths
            assert SOC not in client.snapshot
            await lab.control(lost_soc=False, soc=0)
            await eventually(lambda: client.snapshot.get(SOC) == 0)
            await lab.control(sample="malformed")
            await eventually(lambda: SOC not in client.snapshot)
        finally:
            await client.stop()


async def test_explicit_anonymous_plaintext_is_read_only():
    async with simulator(anonymous=True) as lab:
        client = GXClient({
            "host": "127.0.0.1",
            "port": lab.anonymous_port,
            "security": "plaintext",
        })
        try:
            assert (await client.start()).installation_id == "aabbccddeeff"
            assert client.snapshot[SOC] == 65
        finally:
            await client.stop()
        assert not any(path.startswith("W/") for _, path in traffic(lab))


async def test_cancelling_setup_waits_for_inflight_tls_before_unloading():
    handshake = asyncio.Event()
    release = asyncio.Event()

    async def stalled_broker(reader, writer):
        await reader.read(1024)
        handshake.set()
        await release.wait()
        writer.close()
        await writer.wait_closed()

    async with await asyncio.start_server(stalled_broker, "127.0.0.1", 0) as broker:
        client = GXClient({
            "host": "127.0.0.1",
            "port": broker.sockets[0].getsockname()[1],
            "security": "password",
            "username": "anonymous",
            "password": "test",
        })
        starting = asyncio.create_task(client.start())
        await asyncio.wait_for(handshake.wait(), 3)
        starting.cancel()
        try:
            done, _ = await asyncio.wait({starting}, timeout=0.1)
            assert not done
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await starting


async def test_hub_reconnect_during_busy_loop_discards_old_reports():
    async with simulator() as lab:
        client = GXClient(settings(lab))
        transient = "grid/30/Ac/L1/Power"
        try:
            await client.start()
            async with connection(lab, "transient-meter") as meter:
                meter.publish(f"N/aabbccddeeff/{transient}", '{"value": 500}')
                await eventually(lambda: client.snapshot.get(transient) == 500)
            await drop(lab, writer_id(lab))
            # Paho's network thread can reconnect while HA cannot poll the Hub.
            time.sleep(2)
            assert client.snapshot is None
            await eventually(lambda: client.snapshot is not None)
            assert transient not in client.snapshot
            assert client.snapshot[SOC] == 65
        finally:
            await client.stop()


async def test_only_verified_sessions_forward_all_reports_during_sync():
    power = "system/0/Dc/Battery/Power"
    burst = [(SOC, 20), (power, 0), (SOC, 0), (power, 0)]
    async with simulator(sync_reports=burst) as lab:
        events = []

        def observe(path, reading):
            if path in (SOC, power):
                events.append((path, reading.value))

        client = GXClient(settings(lab), on_report=observe)
        try:
            await lab.control(firmware="v3.49")
            with pytest.raises(UnsupportedFirmware):
                await client.start()
            assert not events
            await lab.control(firmware="v3.85")
            await client.start()
            assert events == burst + [(SOC, 65), (power, 0)]
            events.clear()
            await lab.control(mqtt_outage=True)
            await eventually(lambda: client.status is None)
            await lab.control(mqtt_outage=False)
            await eventually(lambda: client.status is not None)
            assert events == burst + [(SOC, 65), (power, 0)]
            assert not any(path.startswith("W/") for _, path in traffic(lab))
        finally:
            await client.stop()


async def test_ordered_observations_keep_every_soc_transition_and_power_receipt():
    async with simulator() as lab:
        events = []
        client = GXClient(settings(lab), on_report=lambda path, reading: events.append((path, reading)))
        try:
            await client.start()
            events.clear()
            for soc in (20, 0, 20):
                await lab.control(soc=soc, battery=-20)
            power = "system/0/Dc/Battery/Power"
            await eventually(lambda: len([r for p, r in events if p == power]) >= 3)
            assert [r.value for p, r in events if p == SOC] == [20, 0, 20]
            first, second, third = [r for p, r in events if p == power]
            assert first.value == second.value == third.value == -20
            assert first.received_at < second.received_at < third.received_at
            assert first.changed_at == second.changed_at == third.changed_at
        finally:
            await client.stop()


async def test_invalidations_do_not_extend_soc_freshness_or_confirm_ram():
    async with simulator() as lab, connection(lab, "inject") as gx:
        events = []
        client = GXClient(settings(lab), on_report=lambda path, reading: events.append(reading))
        ram = "hub4/0/Overrides/Setpoint"
        try:
            await client.start()
            events.clear()
            for payload in ('{"value":100}', '{"value":101}', '{"value":-1}', '{"value":null}',
                            '{"value":true}', '{"value":1e400}', 'bad', ''):
                gx.publish(f"N/aabbccddeeff/{SOC}", payload)
            for payload in ('{"value":0}', '{"value":null}', '{"value":"0"}', ''):
                gx.publish(f"N/aabbccddeeff/{ram}", payload)
            await eventually(lambda: len(events) >= 12)
            assert [r.state for r in events] == [
                "valid", "invalid", "invalid", "invalid", "invalid", "invalid", "malformed",
                "removed", "valid", "inactive", "invalid", "removed",
            ]
            assert all(r.last_valid_at == events[0].received_at for r in events[:8])
            assert events[8].value == 0
            assert events[9].value is None
        finally:
            await client.stop()


async def test_grid_only_uses_all_confirmed_fresh_phases_and_preserves_receipt_age():
    now = 100.0
    binding = {"phase_count": "3", "grid_source": "phases", "meter": "30",
               "settings": "0", "hub4": "0"}
    async with simulator() as lab, connection(lab, "inject") as gx:
        client = GXClient({**settings(lab), "binding": binding}, clock=lambda: now)
        keys = ("phases", "L1", "L2", "L3")

        def phase_values():
            readings = client.status.readings
            return tuple(readings[key].value for key in keys)

        try:
            await client.start()
            assert phase_values() == (3, 100, 100, 100)
            assert client.status.grid_power.value == 300

            # Update only L1 and the count before the first scheduled read.
            now = 101
            await lab.control(phase_count=3)
            await eventually(lambda: client.status.readings["phases"].received_at == now)
            gx.publish("N/aabbccddeeff/system/0/Ac/Grid/L1/Power", '{"value": -400}')
            await eventually(lambda: phase_values() == (3, -400, 100, 100))
            assert client.status.grid_power.value == -200
            now = 115
            assert not client.status.blockers
            now += 0.1
            assert "soc" in client.status.blockers
            assert client.status.readings["soc"].state == "stale"
            assert client.status.readings["soc"].value is None
            now = 220
            assert client.status.grid_power.value == -200
            assert client.status.grid_power.received_at == 100
            now += 0.1
            assert phase_values() == (3, -400, None, None)
            assert client.status.grid_power.value is None

            await lab.control(grid=-120, battery=50)
            await eventually(lambda: phase_values() == (3, -40, -40, -40))
            assert client.status.grid_power.value == -120
            assert client.status.readings["battery_power"].value == 50
            await lab.control(phase_loss=True)
            await eventually(lambda: phase_values() == (3, -40, None, -40))
            assert client.status.readings["L2"].state == "removed"
            assert client.status.grid_power.value is None
            assert client.status.readings["meter_power"].value == -120

            await lab.control(phase_count=1)
            await eventually(lambda: phase_values() == (1, -40, None, -40))
            await lab.control(phase_loss=False)
            await eventually(lambda: phase_values() == (1, -40, -40, -40))
            assert client.status.grid_power.value is None
            # A normal refresh must still report the mismatch after L2 returns.
            now += 5
            await eventually(lambda: all(
                client.status.readings[key].received_at == now for key in keys
            ))
            assert phase_values() == (1, -40, -40, -40)
            assert client.status.grid_power.value is None
            assert client.status.readings["meter_power"].value == -120

            now += 1
            await lab.control(phase_count=3, grid=450)
            await eventually(lambda: phase_values() == (3, 150, 150, 150))
            assert client.status.grid_power.value == 450
            assert client.status.grid_power.received_at == now
            assert not any(path.startswith("W/") for _, path in traffic(lab))
        finally:
            await client.stop()


CGWACS = "settings/0/Settings/CGwacs"
SLOTS = [f"{CGWACS}/BatteryLife/Schedule/Charge/{i}/Day" for i in range(5)]
GUARDS = {
    f"{CGWACS}/Hub4Mode": 1,
    f"{CGWACS}/BatteryLife/State": 8,
    **dict.fromkeys(SLOTS, -10),
}
ACQUIRED = "system/0/DynamicEss/ChargeControlAcquired"
SCHEDULED = "system/0/Control/ScheduledCharge"


async def test_guards_check_ess_dynamic_ess_and_every_slot_even_when_idle():
    async with simulator(reports=GUARDS) as lab, connection(lab, "inject") as gx:
        client = GXClient({**settings(lab), "binding": {"settings": "0", "hub4": "0"}})

        async def change(path, value):
            gx.publish(f"N/aabbccddeeff/{path}", json.dumps({"value": value}))
            await eventually(lambda: client.snapshot.get(path) == value)
            return client.status.guards

        try:
            await client.start()
            assert client.status.guards.clear
            assert client.status.guards.mode == "Optimized with BatteryLife"
            assert client.status.readings["acquired"].state == "missing"
            assert client.status.readings["scheduled"].state == "missing"
            assert {f"R/aabbccddeeff/{ACQUIRED}", f"R/aabbccddeeff/{SCHEDULED}"} <= {
                path for sender, path in traffic(lab) if sender.startswith("vcc-")
            }
            assert (await change(f"{CGWACS}/Hub4Mode", 2)).clear
            battery = f"{CGWACS}/BatteryLife/State"
            assert (await change(battery, 10)).mode == "Optimized without BatteryLife"
            for value in (9, 0, 13, 1.5, True):
                assert not (await change(battery, value)).clear
            assert (await change(battery, 12)).clear
            for value in (3, 0, 5):
                assert not (await change(f"{CGWACS}/Hub4Mode", value)).clear
            assert (await change(f"{CGWACS}/Hub4Mode", 1)).clear

            mode = "settings/0/Settings/DynamicEss/Mode"
            for value in (1, 4, 5, 6):
                assert not (await change(mode, value)).clear
            for value in (2, 3, 0):
                assert (await change(mode, value)).clear
            for path in ("system/0/DynamicEss/Active", ACQUIRED, SCHEDULED):
                assert not (await change(path, 1)).clear
                assert (await change(path, 0)).clear
            for path in SLOTS:
                for value in (0, 9, -11, 10):
                    assert not (await change(path, value)).clear
                assert (await change(path, -1)).clear
            gx.publish(f"N/aabbccddeeff/{ACQUIRED}", b"")
            await eventually(lambda: ACQUIRED not in client.snapshot)
            assert not client.status.guards.clear
            assert not client.status.blockers
            assert not any(path.startswith("W/") for _, path in traffic(lab))
        finally:
            await client.stop()


async def test_refresh_reads_bound_paths_and_never_uses_an_old_guard_or_meter():
    binding = {"settings": "0", "hub4": "0", "grid_source": "meter", "meter": "7"}
    now = 0.0
    async with simulator(reports=GUARDS) as lab, connection(lab, "inject") as gx:
        client = GXClient({**settings(lab), "binding": binding}, clock=lambda: now)
        try:
            await client.start()
            for path, value in ((ACQUIRED, 0), ("grid/7/Ac/Power", 0)):
                gx.publish(f"N/aabbccddeeff/{path}", json.dumps({"value": value}))
            await eventually(lambda: client.status.grid_power.value == 0)
            assert client.status.guards.clear
            now = 16
            assert not client.status.guards.clear
            await eventually(lambda: client.status.readings["slot_4"].received_at == now)
            assert not client.status.guards.clear
            assert client.status.readings["acquired"].state == "stale"
            requests = {path for sender, path in traffic(lab) if sender.startswith("vcc-")}
            assert f"R/aabbccddeeff/{SOC}" in requests
            assert "R/aabbccddeeff/grid/7/Ac/Power" in requests
            assert "R/aabbccddeeff/grid/30/Ac/Power" not in requests
            assert not any("/Ac/Grid/" in request for request in requests)
            assert "R/aabbccddeeff/grid/7/Ac/Energy/Forward" not in requests
            assert f"R/aabbccddeeff/{CGWACS}/BatteryLife/MinimumSocLimit" not in requests
            await drop(lab, reader_id(lab))
            await eventually(lambda: client.status is None)
            await eventually(lambda: client.status is not None)
            assert client.status.grid_power.value is None
            assert client.status.readings["acquired"].value is None
            assert not client.status.guards.clear
            assert not any(path.startswith("W/") for _, path in traffic(lab))
        finally:
            await client.stop()


async def test_single_phase_refresh_skips_unused_phases_and_defers_fresh_counters():
    binding = {"phase_count": "1", "grid_source": "phases", "meter": "30"}
    reports = {"system/0/Ac/Grid/NumberOfPhases": 1, "grid/30/Ac/Energy/Forward": 40}
    now = 0.0
    async with simulator(reports=reports) as lab:
        client = GXClient({**settings(lab), "binding": binding}, clock=lambda: now)
        try:
            await client.start()
            now = 5
            await eventually(lambda: client.status.grid_power.received_at == now)
            now = 60
            await eventually(lambda: client.status.readings["import"].received_at == now)
            requests = [path for sender, path in traffic(lab) if sender.startswith("vcc-")]
            assert requests.count("R/aabbccddeeff/grid/30/Ac/Energy/Forward") == 1
            assert "R/aabbccddeeff/grid/30/Ac/Power" not in requests
            assert "R/aabbccddeeff/system/0/Ac/Grid/L2/Power" not in requests
            assert "R/aabbccddeeff/system/0/Ac/Grid/L3/Power" not in requests
            assert not any(path.startswith("W/") for _, path in traffic(lab))
        finally:
            await client.stop()
