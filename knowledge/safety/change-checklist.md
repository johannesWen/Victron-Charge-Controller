# Safety change checklist

Use this before implementing or reviewing a change that can affect control. Pick the rows matching the change and trace one successful decision and one interrupted decision. Exercise hardware-facing behavior against the [isolated GX simulator](../../dev/gx/README.md). Never validate on live battery or grid equipment.

## Before editing

- [ ] Identify the [invariant](invariants.md) and the first place the behavior should change. Follow the [control cycle](../architecture/control-cycle.md) from trigger through publication, command and observation.
- [ ] Write the expected sequence of mode, action, requested watts, effective command and measured response. Include where **no write** is permitted and whether cleanup remains owed.
- [ ] Choose a regression test at the affected boundary. Use the fake clock in [GX control tests](../../tests/test_gx_control.py) to vary time independently of reports. Use the [broker tests](../../dev/gx/tests/test_commands.py) for actual MQTT ordering.

## Boundaries to exercise

| Changed behavior | Cases to check |
| --- | --- |
| SOC or recovery | Just below, equal and just above each threshold in both directions. Include zero hysteresis, missing SOC, a crossing between ticks, Force mode and restart inside the band. |
| Grid or feedback | Both signs, zero, a nonzero Idle, tighter limits inside deadband, unsupported steps, stale meter or phase loss, missing price and delayed response to a superseded request. |
| Watchdog or transport | Healthy before grace expires, silence past freshness, an unrelated busy channel, one failed command followed by success, two distinct failures, late echoes and reconnection during a write. |
| Ownership or shutdown | A competing writer, conflict during a save, shutdown while verifying, blocked cleanup, interrupted release, reload and a different installation or actuator binding. |
| Plan or mode | Ordinary restart with a saved schedule, unread storage, edit during restoration, slot boundary and a stop during an update. Verify that release stays Off. |

## Verification

- [ ] Run focused tests from the [test map](../testing/test-map.md). `test_reduced_export_limit_always_preempts_deadband` in [next-tick tests](../../tests/test_next_tick.py) and `test_storage_completion_rechecks_initial_ram_ownership` in [control tests](../../tests/test_gx_control.py) show how to assert the write sequence.
- [ ] For an integration-wide change, follow [repository checks](../../AGENTS.md) with `pytest --cov=custom_components --cov-report=xml --cov-report=term`. [pytest.ini](../../pytest.ini) discovers `tests/` by default. Run `python -m pytest dev/gx/tests` separately for protocol changes using the [simulator prerequisites](../../dev/gx/README.md#run-the-protocol-tests).
- [ ] Compare the resulting status, warnings, stop evidence and pending cleanup with [failure modes](failure-modes.md). Update affected knowledge and [operator guidance](../../docs/index.md) when behavior changes.
