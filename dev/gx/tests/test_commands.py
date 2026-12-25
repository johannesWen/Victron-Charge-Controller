"""ESS command outcomes observed over the two loopback MQTT connections."""

from contextlib import asynccontextmanager
from time import monotonic

import pytest

from victron.client import GXClient
from victron.commands import Commands

from dev.gx.lab import simulator
from dev.gx.tests.test_protocol import RAM, WRITES, connection, drop, eventually, traffic, writer_id
from dev.gx.tests.test_session import GUARDS, reader_id, settings


@asynccontextmanager
async def bound(lab, clock=monotonic):
    client = GXClient({
        **settings(lab),
        "installation_id": "aabbccddeeff",
        "binding": {"settings": "0", "hub4": "0"},
    }, clock=clock)
    try:
        await client.start()
        yield client, Commands(client, clock)
    finally:
        await client.stop()


async def test_only_allowed_metrics_write_and_confirm_against_bound_readings():
    async with simulator(reports=GUARDS) as lab, bound(lab) as (client, commands):
        roles = ["permanent", "ram", "feed_in", "hold", "dc_pv"]
        for role, (_, _, path, expected) in zip(roles, WRITES, strict=True):
            command = commands.send(role, expected)
            assert command.state == "sent"
            assert command.session == client.generation
            assert command.instance == "0"
            await eventually(lambda: client.snapshot[path] == expected)
            commands.tick()
            assert command.state == "confirmed"
            assert command.observation.value == expected
        for role in ("minimum_soc", "system_ess_max_discharge_power"):
            assert commands.send(role, 0).state == "blocked"
        assert [(sender, path) for sender, path in traffic(lab) if path.startswith("W/")] == [
            (writer_id(lab), f"W/aabbccddeeff/{path}") for _, _, path, _ in WRITES
        ]


async def test_device_limits_preserve_requests_and_sentinels():
    async with simulator(reports=GUARDS) as lab, bound(lab) as (client, commands):
        for role, requested, target in [
            ("permanent", 85, 80), ("permanent", -85, -80),
            ("permanent", -12100, -10000), ("ram", 40000, 32767),
            ("ram", -40000, -32767), ("feed_in", 1200000, 1000000),
            ("feed_in", -1, -1), ("hold", -1, -1),
        ]:
            assert commands.effective(role, requested) == target
        for role, value in [
            ("hold", 5), ("feed_in", -2), ("feed_in", -0.5), ("dc_pv", 2),
            ("ram", True), ("ram", float("inf")), ("ram", float("nan")),
        ]:
            command = commands.send(role, value)
            assert command.state == "blocked" and command.reason
        command = commands.send("permanent", 85)
        assert command.requested == 85 and command.value == 80
        await eventually(lambda: client.status.readings["permanent"].value == 80)
        commands.tick()
        assert command.state == "confirmed"
        assert sum(path.startswith("W/") for _, path in traffic(lab)) == 1


@pytest.mark.parametrize(("fault", "outcome"), [("reject", "mismatch"), ("timeout", "timeout")])
async def test_two_reads_one_write_and_a_two_second_deadline(fault, outcome):
    now = 100.0
    async with simulator(reports=GUARDS) as lab, bound(lab, lambda: now) as (client, commands):
        await lab.control(write_mode=fault)
        command = commands.send("permanent", 100)
        assert command.sent_at == 100 and command.deadline == 102
        path = WRITES[0][2]
        read = (reader_id(lab), f"R/aabbccddeeff/{path}")
        for offset, count in [(0.1, 0), (0.5, 1), (1.5, 2), (1.99, 2)]:
            now = 100 + offset
            commands.tick()
            assert command.state == "sent"
            await eventually(lambda: traffic(lab).count(read) == count)
        if fault == "reject":
            await eventually(lambda: client.status.readings["permanent"].received_at > 100)
        now = 102
        commands.tick()
        assert command.state == outcome
        assert traffic(lab).count(read) == 2
        assert sum(topic.startswith("W/") for _, topic in traffic(lab)) == 1


async def test_superseded_delayed_echo_cannot_confirm_new_request_or_cancelled_cleanup():
    async with simulator(reports=GUARDS) as lab, bound(lab) as (client, commands):
        await lab.control(write_mode="delay")
        first = commands.send("ram", 80)
        await eventually(lambda: (writer_id(lab), f"W/aabbccddeeff/{RAM}") in traffic(lab))
        await lab.control(write_mode="timeout")
        second = commands.send("ram", 80)
        assert second.sequence > first.sequence
        assert first.state == "failed"
        await eventually(lambda: client.snapshot[RAM] == 80)
        commands.tick()
        assert second.state == "sent"
        commands.cancel()
        assert second.state == "failed"
        assert not commands.latest
        commands.tick()
        assert not commands.latest


@pytest.mark.parametrize("channel", [writer_id, reader_id])
async def test_loss_invalidates_a_pending_write_even_if_a_new_session_matches(channel):
    async with simulator(reports=GUARDS) as lab, bound(lab) as (client, commands):
        await lab.control(write_mode="timeout")
        command = commands.send("permanent", 50)
        await eventually(lambda: any(t.startswith("W/") for _, t in traffic(lab)))
        await drop(lab, channel(lab))
        await eventually(lambda: client.generation is None)
        assert commands.send("ram", 180).state == "blocked"
        await eventually(lambda: client.generation is not None)
        assert command.session != client.generation
        commands.tick()
        assert command.state == "failed"
        assert sum(t.startswith("W/") for _, t in traffic(lab)) == 1


async def test_guards_and_invalidated_endpoints_checked_again_at_dispatch():
    async with simulator(reports=GUARDS) as lab, bound(lab) as (client, commands):
        assert commands.effective("ram", 180) == 180
        await lab.control(dess=True)
        await eventually(lambda: not client.status.guards.clear)
        assert commands.send("ram", 180).state == "blocked"
        await lab.control(dess=False)
        await eventually(lambda: client.status.guards.clear)
        async with connection(lab, "inject") as gx:
            gx.publish(f"N/aabbccddeeff/{RAM}", b"")
            await eventually(lambda: client.status.readings["ram"].state == "removed")
            assert commands.send("ram", 180).state == "blocked"
        assert not any(t.startswith("W/") for _, t in traffic(lab))
