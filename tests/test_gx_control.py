"""ESS safety policy at the GX reports, wire and durable storage boundaries."""

import asyncio
from types import SimpleNamespace

import pytest

from custom_components.victron_charge_control.victron.control import Control, Targets
from custom_components.victron_charge_control.victron.metrics import ROLES, Reports


class GX:
    """Inject ordered sensor faults and advance watchdog time without sleeping."""

    generation = "ready"
    now = 0.0

    def __init__(self):
        self.writes = []
        self.reads = []
        self.saved = {}
        self.reports = Reports(self.clock)
        self.sample(
            hub_mode=1, battery_life=2, dess_mode=0, dess_active=0, soc=60,
            slot_0=-1, slot_1=-1, slot_2=-1, slot_3=-1, slot_4=-1,
            permanent=0, ram=None, feed_in=-1, hold=None, dc_pv=0,
        )

    def clock(self):
        return self.now

    def sample(self, **values):
        for role, value in values.items():
            self.reports.record(ROLES[role].path.format("0"), value, self.now)

    @property
    def status(self):
        if self.generation:
            return self.reports.status({"settings": "0", "hub4": "0"})

    def instance(self, role):
        return "0"

    def request_read(self, role, *, since=None):
        self.reads.append(role)
        return True

    def metric(self, role):
        return SimpleNamespace(
            min_value=-10000, max_value=10000, step=10 if role == "permanent" else 1,
            set=lambda v: self.writes.append((role, v.value[0] if role == "dc_pv" else v)),
        )

    async def save(self, data):
        self.saved = data

    def control(self, **options):
        return Control(self, self.saved, self.save, lambda: None, clock=self.clock, **options)


@pytest.mark.parametrize("record", [
    None, {"hold": "no"},
    {"hold": False, "reason": None, "previous_mode": None, "conflict": True, "ram": None},
])
async def test_uncertain_obligations_block_every_path(record):
    gx = GX()
    gx.saved = record
    control = gx.control()
    control.tick()
    assert control.latched and control.blocker
    assert not control.release()
    assert not control.select("manual")
    await control.shutdown()
    assert gx.writes == []
    assert gx.saved == record


@pytest.mark.parametrize("grace", [0, 90, 600])
async def test_missing_data_during_grace_then_persistent_stop(grace):
    gx = GX()
    gx.sample(soc=None)
    control = gx.control(**({} if grace == 90 else {"grace": grace}))
    control.select("manual", Targets(ram=1000))
    assert gx.writes == []
    if grace:
        gx.now = grace - 1
        gx.sample(hub_mode=2, battery_life=10, dess_mode=0, dess_active=0,
                  slot_0=-1, slot_1=-1, slot_2=-1, slot_3=-1, slot_4=-1,
                  ram=None, feed_in=0, permanent=0)
        control.tick()
        assert not control.latched
    gx.now = grace
    control.tick()
    assert gx.writes == []
    assert control.mode == "off" and "soc" in control.reason.lower()
    await control.flush()
    resumed = gx.control()
    assert resumed.latched and resumed.previous_mode == "manual"
    assert not resumed.select("auto")
    assert not resumed.release()
    gx.sample(soc=50)
    assert resumed.release()
    assert not resumed.select("auto")
    await resumed.flush()
    assert resumed.mode == "off" and not gx.control().latched
    assert gx.writes == []


async def test_permanent_idle_then_bounded_active_ram_and_periodic_refresh():
    gx = GX()
    gx.sample(permanent=50)
    control = gx.control(idle=28, maximum=3000)
    assert control.select("manual", Targets(ram=5000))
    await control.flush()
    assert gx.writes == [("permanent", 20)]
    gx.now = 1
    gx.sample(permanent=50)
    control.tick()
    gx.now = 2
    control.tick()
    assert control.commands.latest["permanent"].state == "mismatch"
    gx.now = 5
    control.tick()
    assert gx.writes == [("permanent", 20)]
    gx.now = 6
    gx.sample(permanent=20)
    control.tick()
    assert gx.reads[-1] == "permanent"
    assert gx.writes == [("permanent", 20)]
    gx.now = 6.1
    gx.sample(permanent=20)
    control.tick()
    await control.flush()
    assert gx.writes == [("permanent", 20), ("ram", 3000)]
    gx.now = 7
    gx.sample(ram=3000)
    control.tick()
    assert control.commands.latest["ram"].state == "confirmed"
    assert control.commands.latest["ram"].requested == 5000
    assert control.commands.latest["ram"].value == 3000
    assert not control.warnings
    gx.now = 11.1
    control.tick()
    assert gx.writes == [("permanent", 20), ("ram", 3000), ("ram", 3000)]


@pytest.mark.parametrize("role,value", [("soc", 101), ("soc", None), ("ram", "bad"), ("permanent", None)])
async def test_first_healthy_sample_ends_grace_and_invalid_data_trips(role, value):
    gx = GX()
    control = gx.control(grace=600)
    assert control.select("manual", Targets(ram=1000))
    await control.flush()
    gx.now = 1
    gx.sample(ram=1000)
    control.tick()
    gx.sample(**{role: value})
    control.tick()
    assert control.latched and control.mode == "off"
    assert role in control.reason
    gx.now = 2
    gx.sample(soc=50, permanent=0, ram=1000)
    control.tick()
    await control.flush()
    assert gx.writes == [("ram", 1000), ("ram", 0)]
    assert not control.release()
    gx.now = 3
    gx.sample(ram=0)
    control.tick()
    await control.flush()
    assert control.cleanup == ()
    gx.now = 9
    control.tick()
    assert len(gx.writes) == 2
    assert control.release()
    await control.flush()
    restored = gx.control()
    assert not restored.latched and not restored.cleanup and restored.mode == "off"


async def test_two_failed_windows_are_required_even_with_many_timer_ticks():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    for instant in [0.5, 1.5, 2, 2.1, 4.9, 5, 5.5, 6.5]:
        gx.now = instant
        control.tick()
        assert not control.latched
    assert gx.writes == [("ram", 1000), ("ram", 1000)]
    assert gx.reads == ["ram"] * 4
    gx.now = 7
    control.tick()
    await control.flush()
    assert control.mode == "off" and control.latched
    assert gx.writes[-1] == ("ram", 0)


async def test_failed_reads_latch_and_restore_without_untrusted_command_text():
    class UnreadableGX(GX):
        def request_read(self, role, *, since=None):
            return False

    gx = UnreadableGX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    for instant in [0.5, 5, 5.5]:
        gx.now = instant
        control.tick()
    await control.flush()
    assert control.mode == "off" and control.latched
    event = gx.saved["last_watchdog"]
    assert event["command"]["reason"] == "GX read failed"
    event["timestamp"] = "private-token"
    event["command"]["reason"] = "private-token"
    restored = gx.control()
    assert restored.latched and not restored.select("manual")
    assert restored.last_watchdog["timestamp"] is None
    assert "command" not in restored.last_watchdog
    assert "private-token" not in repr(restored.last_watchdog)


async def test_lone_deviation_suspends_refresh_but_repeated_deviation_blocks_cleanup():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    gx.now = 1
    gx.sample(ram=1000)
    control.tick()
    gx.now = 4
    gx.sample(ram=20)
    control.tick()
    assert gx.reads == ["ram"]
    gx.now = 5
    control.tick()
    assert gx.writes == [("ram", 1000)]
    gx.sample(ram=1000)
    control.tick()
    await control.flush()
    assert gx.writes == [("ram", 1000)] * 2
    gx.now = 6
    gx.sample(ram=1000)
    control.tick()
    gx.now = 7
    gx.sample(ram=400)
    control.tick()
    gx.now = 8
    gx.sample(ram=400)
    control.tick()
    await control.flush()
    assert control.conflict and control.latched
    resumed = gx.control()
    resumed.tick()
    assert resumed.conflict and not resumed.release()
    assert len(gx.writes) == 2
    gx.now = 9
    gx.sample(ram=None)
    resumed.tick()
    await resumed.flush()
    assert gx.writes[-1] == ("ram", 0)
    gx.now = 10
    gx.sample(ram=0)
    resumed.tick()
    await resumed.flush()
    assert resumed.release()
    assert not resumed.select("auto")
    await resumed.flush()
    assert not resumed.conflict


@pytest.mark.parametrize("generation", [None, "new"])
async def test_loss_invalidates_a_write_even_if_a_new_session_is_already_available(generation):
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    gx.sample(dess_mode=1, ram=1000)
    gx.generation = generation
    gx.now = 1
    control.tick()
    assert control.mode == "off" and control.latched
    await control.flush()
    gx.generation = "reconnected"
    gx.sample(dess_mode=1, ram=1000)
    resumed = gx.control()
    resumed.tick()
    assert not resumed.select("auto")
    assert gx.writes == [("ram", 1000)]
    gx.sample(dess_mode=0)
    resumed.tick()
    assert gx.writes[-1] == ("ram", 0)


async def test_owned_hold_is_saved_before_dispatch_and_released_after_restart():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(hold=True))
    assert gx.writes == []
    await control.flush()
    assert ("hold", 0) in gx.writes and gx.saved
    gx.now = 1
    gx.sample(hold=0, ram=0)
    control.tick()
    gx.now = 5
    control.tick()
    assert gx.writes.count(("hold", 0)) == 2

    resumed = gx.control()
    assert not resumed.select("auto")
    resumed.tick()
    assert gx.writes.count(("hold", -1)) == 1
    gx.now = 6
    gx.sample(ram=0)
    resumed.tick()
    await resumed.flush()
    assert "hold" in resumed.cleanup and gx.saved
    gx.sample(hold=-1)
    resumed.tick()
    assert not resumed.select("auto")
    await resumed.flush()
    assert gx.saved == {} and not resumed.cleanup
    gx.now = 12
    resumed.tick()
    assert gx.writes.count(("hold", -1)) == 1


@pytest.mark.parametrize(("role", "limits"), [
    ("ram", {"step": 0.5}),
    ("ram", {"min_value": 50}),
    ("feed_in", {"max_value": None}),
])
async def test_incompatible_device_limits_block_export(role, limits):
    class LimitedGX(GX):
        def metric(self, key):
            metric = super().metric(key)
            if key == role:
                vars(metric).update(limits)
            return metric

    gx = LimitedGX()
    control = gx.control()
    control.select("manual", Targets(ram=-3000, feed_in=400 if role == "feed_in" else None))
    await control.flush()
    assert control.commands.latest[role].state == "blocked"
    assert gx.writes == ([("ram", 0)] if role == "feed_in" else [])


async def test_export_waits_for_confirmed_limit_and_remains_clamped_without_new_decision():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=-3000, feed_in=400))
    await control.flush()
    assert ("feed_in", 400) in gx.writes
    assert all(value >= 0 for role, value in gx.writes if role == "ram")
    gx.now = 1
    gx.sample(feed_in=400, ram=0)
    control.tick()
    await control.flush()
    assert gx.writes[-1] == ("ram", -400)
    gx.now = 2
    gx.sample(ram=-400)
    control.tick()
    control.select("manual", Targets(ram=-3000))
    gx.now = 6
    control.tick()
    assert gx.writes.count(("ram", -400)) == 2
    gx.sample(feed_in=None)
    control.tick()
    await control.flush()
    assert gx.writes[-1] == ("ram", 0)
    assert not control.latched
    assert gx.writes.count(("feed_in", 400)) == 1


async def test_failed_hold_and_dc_switch_warn_then_retry_without_stopping_import():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000, hold=True, dc_pv=True))
    await control.flush()
    gx.now = 1
    gx.sample(ram=1000)
    control.tick()
    gx.now = 2
    control.tick()
    assert set(control.warnings) == {"hold", "dc_pv"}
    gx.now = 5
    control.tick()
    assert gx.writes.count(("ram", 1000)) == 2
    assert gx.writes.count(("hold", 0)) == 2
    assert gx.writes.count(("dc_pv", 1)) == 2
    gx.now = 5.5
    gx.sample(ram=1000, hold=0, dc_pv=1)
    control.tick()
    gx.now = 6
    gx.sample(hold=0, dc_pv=1)
    control.tick()
    assert not control.warnings
    control.select("off")
    await control.flush()
    assert gx.writes.count(("dc_pv", 1)) == 2
    assert ("dc_pv", 0) not in gx.writes


async def test_late_setting_echo_requires_independent_current_evidence():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=-1000, feed_in=400))
    await control.flush()
    gx.now = 1
    gx.sample(ram=0)
    control.tick()
    gx.now = 2
    control.tick()
    gx.now = 3
    gx.sample(feed_in=400)
    control.tick()
    await control.flush()
    assert gx.reads[-1] == "feed_in"
    assert ("ram", -400) not in gx.writes
    gx.now = 4
    gx.sample(feed_in=400)
    control.tick()
    await control.flush()
    assert gx.writes[-1] == ("ram", -400)
    assert gx.writes.count(("feed_in", 400)) == 1


async def test_unrelated_discharge_override_cannot_be_held_or_released():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(hold=True))
    await control.flush()
    gx.now = 1
    gx.sample(hold=0, ram=0)
    control.tick()
    gx.now = 5
    gx.sample(hold=250)
    control.tick()
    assert gx.writes.count(("hold", 0)) == 1
    assert "hold" in control.warnings
    control.select("off")
    await control.flush()
    assert ("hold", -1) not in gx.writes
    assert "hold" in control.cleanup


async def test_failure_to_save_verified_release_keeps_obligation_visible():
    gx = GX()

    async def save(record):
        if not record:
            raise OSError("Storage unavailable")
        gx.saved = record

    control = Control(gx, {}, save, lambda: None, clock=gx.clock)
    control.select("manual", Targets(hold=True))
    await control.flush()
    gx.now = 1
    gx.sample(hold=0, ram=0)
    control.tick()
    control.select("off")
    gx.now = 2
    gx.sample(hold=-1, ram=0)
    control.tick()
    await control.flush()
    assert control.latched and "hold" in control.cleanup
    assert not control.release()
    assert not control.select("manual", Targets(hold=True))
    assert gx.writes.count(("hold", 0)) == 1
    assert "hold" in gx.control().cleanup


async def test_storage_delay_does_not_mask_a_guard_transition_or_issue_an_unowned_release():
    gx = GX()
    writing, finish = asyncio.Event(), asyncio.Event()

    async def save(record):
        writing.set()
        await finish.wait()
        gx.saved = record

    control = Control(gx, {}, save, lambda: None, clock=gx.clock)
    control.select("manual", Targets(ram=1000, hold=True))
    await writing.wait()
    gx.sample(slot_4=8)
    control.tick()
    assert control.mode == "off" and control.latched
    finish.set()
    await control.flush()
    gx.sample(slot_4=-1)
    control.tick()
    await control.flush()
    assert gx.writes == []
    assert not control.cleanup


async def test_shutdown_allows_readback_before_the_client_is_torn_down():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000, hold=True))
    await control.flush()
    gx.now = 1
    gx.sample(hold=0, ram=1000)
    control.tick()
    stopping = asyncio.create_task(control.shutdown())
    await asyncio.sleep(0)
    assert ("ram", 0) in gx.writes and ("hold", -1) in gx.writes
    assert not stopping.done()
    gx.now = 2
    gx.sample(hold=-1, ram=0)
    control.tick()
    await stopping
    assert not control.cleanup and gx.saved == {}
    assert not control.select("manual")


async def test_busy_transport_cannot_extend_the_fifteen_second_soc_deadline():
    gx = GX()
    control = gx.control()
    control.select("manual")
    await control.flush()
    for instant in [1, 5, 6, 10, 11, 15]:
        gx.now = instant
        gx.sample(ram=0, permanent=0, battery_power=1, hub_mode=2, battery_life=10,
                  dess_mode=0, dess_active=0, slot_0=-1, slot_1=-1,
                  slot_2=-1, slot_3=-1, slot_4=-1)
        control.tick()
        assert not control.latched
    gx.now = 15.01
    control.tick()
    assert control.mode == "off" and "soc" in control.reason.lower()
    await control.flush()


@pytest.mark.parametrize("role,value", [
    ("hub_mode", 3), ("hub_mode", 88), ("battery_life", 9),
    ("battery_life", 99), ("dess_mode", 1), ("dess_active", 1),
    ("acquired", 1), ("scheduled", 1), ("slot_0", 0), ("slot_4", 9), ("slot_2", -0.5),
])
async def test_conflicting_controls_block_initial_and_cleanup_writes(role, value):
    gx = GX()
    gx.sample(**{role: value})
    control = gx.control()
    assert not control.select("manual")
    await control.flush()
    assert control.blocker and not control.release()
    await control.shutdown()
    assert gx.writes == []


async def test_storage_completion_rechecks_initial_ram_ownership():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    gx.sample(ram=750)
    await control.flush()
    assert gx.writes == []
    assert control.mode == "off" and control.blocker
    gx.sample(ram=None)
    control.tick()
    await control.flush()
    assert gx.writes == []


async def test_storage_completion_cannot_claim_another_writers_hold():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(hold=True))
    gx.sample(hold=0)
    await control.flush()
    control.select("off")
    await control.flush()
    assert all(role != "hold" for role, _ in gx.writes)
    assert "hold" not in control.cleanup


async def test_takeover_to_idle_does_not_authorize_another_ram_write():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    for instant, value in [(1, 1000), (2, 0), (3, 0)]:
        gx.now = instant
        gx.sample(ram=value)
        control.tick()
    await control.flush()
    assert control.conflict
    assert gx.writes == [("ram", 1000)]


async def test_waiting_for_new_idle_confirmation_preserves_takeover_detection():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    gx.now = 1
    gx.sample(ram=1000)
    control.tick()
    gx.now = 2
    gx.sample(permanent=100)
    control.tick()
    for instant in [3, 4]:
        gx.now = instant
        gx.sample(ram=900)
        control.tick()
    await control.flush()
    assert control.conflict and control.latched
    assert gx.writes == [("ram", 1000), ("permanent", 0)]


@pytest.mark.parametrize("enable", [False, True])
async def test_dc_pv_enable_waits_for_confirmed_feed_in_but_disable_is_immediate(enable):
    gx = GX()
    gx.sample(dc_pv=int(not enable))
    control = gx.control()
    control.select("manual", Targets(feed_in=400, dc_pv=enable))
    await control.flush()
    assert ("feed_in", 400) in gx.writes
    assert [w for w in gx.writes if w[0] == "dc_pv"] == ([] if enable else [("dc_pv", 0)])
    gx.now = 1
    gx.sample(feed_in=400, ram=0)
    control.tick()
    await control.flush()
    assert gx.writes.count(("dc_pv", int(enable))) == 1


async def test_identical_refresh_does_not_hide_takeover_during_verification():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    gx.now = 1
    gx.sample(ram=1000)
    control.tick()
    gx.now = 5
    control.tick()
    assert gx.writes == [("ram", 1000)] * 2
    for instant in [5.1, 5.2, 10]:
        gx.now = instant
        gx.sample(ram=750)
        control.tick()
    await control.flush()
    assert control.conflict and control.latched
    assert gx.writes == [("ram", 1000)] * 2


async def test_invalid_ram_after_takeover_cannot_authorize_hold_release():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000, hold=True))
    await control.flush()
    for instant, value in [(1, 1000), (2, 300), (3, 300), (4, "bad")]:
        gx.now = instant
        gx.sample(ram=value, hold=0)
        control.tick()
    await control.flush()
    assert control.conflict and "hold" in control.cleanup
    assert ("hold", -1) not in gx.writes
    gx.now = 5
    gx.sample(ram=None)
    control.tick()
    await control.flush()
    assert ("hold", -1) in gx.writes


@pytest.mark.parametrize("stop", ["off", "soc", "restart"])
@pytest.mark.parametrize("target,deviation", [(1000, 0), (0, None)])
async def test_stop_with_unresolved_deviation_needs_fresh_ownership(stop, target, deviation):
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=target, hold=True))
    await control.flush()
    gx.now = 1
    gx.sample(ram=target, hold=0)
    control.tick()
    gx.now = 2
    gx.sample(ram=deviation)
    control.tick()
    assert gx.reads[-1] == "ram"
    before = gx.writes.copy()
    if stop == "soc":
        gx.sample(soc=None)
        control.tick()
    else:
        control.select("off")
    await control.flush()
    if stop == "restart":
        control = gx.control()
        control.tick()
    assert control.mode == "off" and control.cleanup
    assert gx.writes == before
    gx.now = 3
    gx.sample(ram=target)
    control.tick()
    await control.flush()
    assert gx.writes[len(before):] == [("hold", -1), ("ram", 0)]


async def test_watchdog_stop_during_deviation_retains_takeover_check_and_original_reason():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    gx.now = 1
    gx.sample(ram=1000)
    control.tick()
    gx.now = 2
    gx.sample(ram=0, soc=None)
    control.tick()
    await control.flush()
    assert gx.writes == [("ram", 1000)]
    resumed = gx.control()
    resumed.tick()
    gx.now = 3
    gx.sample(ram=0, soc=60)
    resumed.tick()
    await resumed.flush()
    assert resumed.conflict and "soc" in resumed.reason
    assert resumed.previous_mode == "manual" and not resumed.release()
    assert gx.writes == [("ram", 1000)]


@pytest.mark.parametrize("restart", [False, True])
async def test_off_retries_unverified_permanent_idle_even_before_first_ram(restart):
    gx = GX()
    gx.sample(permanent=50)
    control = gx.control()
    control.select("manual")
    await control.flush()
    gx.now = 2
    control.tick()
    control.select("off")
    await control.flush()
    assert control.cleanup == ("permanent",)
    assert gx.writes == [("permanent", 0)]
    if restart:
        control = gx.control()
        control.tick()
        assert control.cleanup == ("permanent",)
    gx.now = 63
    gx.sample(hub_mode=1, battery_life=2, dess_mode=0, dess_active=0, soc=60,
              slot_0=-1, slot_1=-1, slot_2=-1, slot_3=-1, slot_4=-1,
              permanent=50, ram=None, feed_in=-1)
    control.tick()
    assert gx.writes == [("permanent", 0)] * 2
    for instant in [63.1, 63.6, 64]:
        gx.now = instant
        gx.sample(permanent=0)
        control.tick()
    await control.flush()
    assert not control.cleanup and gx.saved == {}
    assert gx.writes == [("permanent", 0)] * 2


@pytest.mark.parametrize("limit,requested,idle", [
    (None, None, 0), (0, None, 0), (103, None, -100),
    (-1, None, -200), (-1, 100, 0),
])
async def test_negative_idle_obeys_verified_feed_in_through_off(limit, requested, idle):
    gx = GX()
    gx.sample(permanent=50, feed_in=limit)
    control = gx.control(idle=-200)
    control.select("manual", Targets(feed_in=requested))
    await control.flush()
    assert ("permanent", idle) in gx.writes
    gx.now = 1
    gx.sample(permanent=idle)
    control.tick()
    await control.flush()
    assert ("ram", idle) in gx.writes
    gx.now = 1.5
    gx.sample(ram=idle)
    control.tick()
    control.select("off")
    await control.flush()
    assert gx.writes.count(("ram", idle)) == 2
    assert [w for w in gx.writes if w[0] == "permanent"] == [("permanent", idle)]
    gx.now = 2
    gx.sample(ram=idle)
    control.tick()
    await control.flush()
    assert not control.cleanup


async def test_manual_after_clean_off_does_not_inherit_ram_cleanup_confirmation():
    gx = GX()
    control = gx.control()
    control.select("manual", Targets(ram=1000))
    await control.flush()
    gx.now = 1
    gx.sample(ram=1000)
    control.tick()
    control.select("off")
    gx.now = 2
    gx.sample(ram=0)
    control.tick()
    await control.flush()
    assert not control.cleanup
    assert control.select("manual")
    await control.flush()
    assert gx.writes == [("ram", 1000), ("ram", 0), ("ram", 0)]
    assert not control.blocker


async def test_owned_hold_refresh_and_release_do_not_wait_for_idle_verification():
    gx = GX()
    gx.sample(permanent=50)
    control = gx.control()
    request = Targets(ram=1000, hold=True)
    control.select("manual", request)
    await control.flush()
    assert gx.writes == [("permanent", 0)]
    gx.now = 1
    gx.sample(permanent=0)
    control.tick()
    await control.flush()
    assert ("hold", 0) in gx.writes
    gx.now = 2
    gx.sample(hold=0, ram=1000)
    control.tick()
    gx.writes.clear()
    gx.now = 6
    gx.sample(permanent=50)
    control.tick()
    await control.flush()
    assert gx.writes == [("hold", 0)]
    gx.now = 7
    gx.sample(hold=0)
    control.select("manual", Targets(ram=1000))
    await control.flush()
    assert gx.writes == [("hold", 0), ("hold", -1)]


async def test_price_outage_cannot_relax_an_export_clamp_across_off_and_restart():
    gx = GX()
    gx.sample(feed_in=400)
    control = gx.control()
    control.select("force_discharge", Targets(ram=-3000, feed_in=400))
    await control.flush()
    assert gx.writes == [("ram", -400)]
    gx.now = 1
    gx.sample(ram=-400, feed_in=5000)
    outage = Targets(ram=-3000, price_unavailable=True)
    control.select("force_discharge", outage)
    control.select("off")
    gx.now = 2
    gx.sample(ram=0)
    control.tick()
    await control.flush()
    assert not control.cleanup
    gx.writes.clear()
    resumed = gx.control()
    assert resumed.select("force_discharge", outage)
    await resumed.flush()
    assert gx.writes == [("ram", -400)]
    gx.now = 3
    gx.sample(ram=-400)
    resumed.select("force_discharge", Targets(ram=-3000, feed_in=5000))
    await resumed.flush()
    assert gx.writes[-1] == ("ram", -3000)
