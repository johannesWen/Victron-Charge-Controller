# GX authority, writes and cleanup

Read this before changing a GX write, a retry, an ownership check or shutdown. [Control.tick](../../custom_components/victron_charge_control/victron/control.py) evaluates the latest state on the HA event loop. Reports, timer ticks and completed saves can all advance it. The [watchdog guide](../safety/failure-modes.md) distinguishes a warning from a latched stop.

## Authority at dispatch

A [synchronized session](gx-transport.md) supplies evidence. The controller also checks configuration, restoration, durable safety state, ESS guards, reading availability and RAM ownership. [check_guards](../../custom_components/victron_charge_control/victron/availability.py) accepts Hub4 modes 1 or 2 with BatteryLife states 1–8 or 10–12. Dynamic ESS mode must be 0, 2 or 3 and active must be 0. Acquired control and scheduled charge must be zero if supported. All five slot days must be disabled (−10 through −1). An unknown required guard blocks even cleanup.

[Commands.send](../../custom_components/victron_charge_control/victron/commands.py) rechecks authority and target availability, resolves the bound writable metric, and registers the request before calling its setter. `_target` respects the device range and integral step, rounding toward zero without increasing magnitude. Sentinel values require explicit handling. Preserve the requested watts separately from the effective command.

| Role | Write contract |
| --- | --- |
| `permanent` | `_ensure_idle` corrects a fresh difference from bounded Idle at most once per minute. Active RAM waits for a verified match. |
| `ram` | `_active` saves the obligation before the active write. A missing RAM target requests Idle. Unchanged active targets refresh every five seconds. [Paired charging](../domain/grid-setpoints.md#trace-asynchronous-charge-reports) can repeat a confirmed value during a small meter adjustment. The repeated command still needs its own readback. Deadband cannot preserve a target outside current limits. |
| `feed_in` | `_setting` changes a verified difference. Unverified limits withhold export. Only −1 permits unlimited export. |
| `dc_pv` | Enabling waits for a verified feed-in limit. Disabling can proceed without that limit. |
| `hold` | `_discharge` can acquire an inactive or unlimited override after saving the obligation. It refreshes zero while held and requests −1 to release. An existing unowned zero does not authorize takeover. |

## Readback window

`Commands.tick` checks the latest command per role against its session and instance. A valid matching observation must arrive strictly after send and no later than the two-second deadline. Up to two verification reads are due at 0.5 and 1.5 seconds. A periodic read can satisfy the first request. A valid differing final observation yields `mismatch` at the deadline. Missing or unusable evidence yields `timeout`. A read or publish error can fail sooner.

GX returns no command ID. Superseding an unresolved write leaves that role uncertain. A matching echo alone cannot confirm the replacement. Verification needs an observation, a new read and a subsequent match. For unresolved settings, `_verified_setting` can request a separate fresh check after a late match.

For example, `test_permanent_idle_then_bounded_active_ram_and_periodic_refresh` in [control tests](../../tests/test_gx_control.py) asks for 28 W Idle on a 10 W device step. A late report of 20 W triggers a reread. Only the next 20 W report allows the active request of 5,000 W to proceed at its bounded 3,000 W target.

## Ownership and Off

`_ownership` refuses an unexplained initial RAM override. After confirmation, one deviation suspends dispatch for a fresh read. A repeated mismatch records a conflict. Even a competing value equal to Idle cannot authorize overwriting it. Wait for fresh inactive evidence before resuming the owed reset.

`_cleanup` attempts owned hold release and ensures permanent Idle before resetting owed RAM to Idle. RAM cleanup requires confirmation. A restored hold already inactive or unlimited needs no additional release. Keep pending obligations visible until saved. Cleanup does not restore prior feed-in or DC PV settings.

[The coordinator](../../custom_components/victron_charge_control/coordinator.py) passes export price availability to `Control.finish_restore` after loading the plan. That call can dispatch cleanup immediately. While Off, `Control.select` accepts revised price evidence. [Grid Feed-in Control](../../custom_components/victron_charge_control/switch.py) uses `async_refresh_operator_control` so enabling the guard takes effect before HA can defer its refresh. The `reenabled` case in `test_negative_idle_cleanup_during_price_outage` clears Dynamic ESS immediately after that switch edit. Shutdown supplies no new decision and retains the last one.

During a price outage with feed-in control enabled, `_bounded_export` applies both the saved restriction and the current verified limit. In `test_restored_idle_uses_tighter_verified_limit` in the [stop rehearsal](../../tests/test_gx_stop_rehearsal.py), a saved 400 W limit and −500 W Idle yield −400 W against unlimited, −200 W against 200 W, and 0 W against a missing or invalid reading.

[GXRuntime.stop](../../custom_components/victron_charge_control/victron/runtime.py) keeps MQTT available while `Control.shutdown` allows up to two seconds for outstanding cleanup verification and flushes saves. Unfinished work remains scoped to the original installation, settings and Hub4 instances. See [state and persistence](../architecture/state-and-persistence.md).

## Verification

Use `test_superseded_delayed_echo_cannot_confirm_new_request_or_cancelled_cleanup` in [command tests](../../dev/gx/tests/test_commands.py). In [control tests](../../tests/test_gx_control.py), compare `test_takeover_to_idle_does_not_authorize_another_ram_write`, `test_owned_hold_is_saved_before_dispatch_and_released_after_restart` and `test_shutdown_allows_readback_before_the_client_is_torn_down`.
