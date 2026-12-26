# Choosing a regression test

Read this when reproducing an incident or choosing a fixture. Start where the
wrong result first becomes observable. Follow the [test map](test-map.md)
to the caller that could mask it and check that boundary too.

## Match the fixture to the claim

- For one decision after setup, use the [coordinator fixture](../../tests/conftest.py).
  It starts with empty data, sets `_controls_ready` and mocks
  `async_request_refresh`. Drive the update explicitly. A recorded refresh
  request alone says nothing about the next decision.
- For watchdog windows, build `GX` in [control tests](../../tests/test_gx_control.py).
  Advance `gx.now`, inject `gx.sample(...)` and call `control.tick()` independently.
  Inspect reads, ordered writes and saved state. Vary elapsed time while
  holding report count fixed, then repeat with many reports in one window.
- [PolicyGX](../../tests/policy_gx.py) adapts legacy HA fixture inputs to GX
  reports for the real guard. Successful setters normally echo values. Use
  `fail` for failure before publication, `lost` for uncertainty after the
  write and `defer` to hold back the echo. For a real connection, report
  ordering or broker traffic use the [loopback lab](gx-simulator.md).
- For registration, access checks or platform behavior, use
  `controller_hass` from [GX flow tests](../../tests/test_gx_flow.py).
  It loads HA in a temporary directory, skips dependency installation and
  unloads entries on exit. Exercise the service as the intended caller.
  [Shared fixtures](../../tests/conftest.py) patch missing HA symbols at
  import time, so mock success alone cannot establish version compatibility.

## Reproduce startup and storage races

Follow [entry setup](../../custom_components/victron_charge_control/__init__.py)
through [coordinator](../../custom_components/victron_charge_control/coordinator.py)
`async_setup` and `_async_restore_schedule`. Build a fresh coordinator for
startup ordering. The autouse `patch_store` fixture replaces `coordinator.Store`
with one in-memory store per test, shared across coordinator instances.
Seed `mock_store._data`, trigger the early setter and drain
`mock_hass._scheduled_tasks` before checking the next load. A constant
load result would hide an overwrite. See `TestSetupRaceWithTextEntityRestore`
in [coordinator tests](../../tests/test_coordinator.py).

Even a real HA instance can still use that fake. For disk-backed reloads,
follow the local `patch_store` override in [history tests](../../tests/test_gx_history.py).
For a full restart reuse the same temporary directory across
`controller_instance` contexts as in [stop rehearsal](../../tests/test_gx_stop_rehearsal.py).
Assert what survived and what remained prohibited before fresh reports arrived.

## Reduce an incident

Follow the [diagnostic regression recipe](../../docs/reference/diagnostics-regression.md).
Keep archives and identifying details private. Recreate only synthetic values,
units, timing and order. Start before the transition that established the
latch. Mark a missing predecessor as unknown. Compare decision sequence and
configuration revision, then match the decision and command IDs. A sampled
chart may omit an intermediate transition.

## Verification

Run the focused case before and after the fix. For a model of paired tests,
compare `test_same_soc_retains_the_actual_latch_history` in
[recorded decisions](../../tests/test_recorded_decisions.py) with
`test_solar_only_release_after_min_soc` in [HA replay](../../tests/test_gx_replay.py).
Two visits to the same SOC have different targets. The replay checks
equality at the release boundary and the actual sequence of writes.
Use the [change checklist](../safety/change-checklist.md) for additional
faults and verify that simulator cases ran.
