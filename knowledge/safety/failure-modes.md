# Failure modes and watchdog stops

Read this when a target is missing, control switches Off or a restart leaves pending cleanup. Start with [gx_status](../../custom_components/victron_charge_control/victron/status.py). Compare `reason` for the latched event, `blocker` for the current obstacle, `warnings` by actuator and `cleanup` for outstanding work. `last_watchdog` can remain populated after release.

## What makes the watchdog stop

[GXRuntime](../../custom_components/victron_charge_control/victron/runtime.py) advances [Control.tick](../../custom_components/victron_charge_control/victron/control.py) on reports and a 100 ms timer once ready. The timer checks deadlines even during silence. The startup grace period defaults to 90 seconds and can be set from 0 to 600 seconds. The first unblocked safety check ends it early. Grace can defer a stop for missing readings. It never grants permission to dispatch with those readings missing.

| Evidence | Response during active control |
| --- | --- |
| Either MQTT channel lost or generation replaced | Cancel expectations and latch Off immediately. Even a matching report from the next generation cannot confirm an old write. |
| Required ESS guard unknown or conflicting | Latch Off immediately, including during grace. Withhold cleanup while the conflict remains. |
| SOC, permanent or RAM reading missing, invalid or stale | Withhold active dispatch. Latch Off once grace ends. Required readings expire when older than 15 seconds, regardless of other traffic. Explicitly inactive RAM is usable for ownership assessment. |
| Two consecutive failed RAM commands | Latch Off with evidence from the second failure. `_check_verification` counts distinct failed sequences once. Confirmation resets the count. Two reads in one [verification window](../integration/gx-control.md#readback-window) are still one attempt. |
| Deviation after confirmed RAM | Suspend dispatch for a fresh read. Repeated mismatch records a conflict and latches Off. An unexplained preexisting override can also stop activation. |
| Uncertain safety record or failed durable save | Block writes and release. A missing record after initialization can represent lost obligations. Keep evidence for the original binding. |

For an unchanged RAM target with silent readback, the [fake clock test](../../tests/test_gx_control.py) sends at 0 seconds, times out at 2, refreshes at 5 and trips at 7. A failed read can end either attempt sooner. Avoid implementing a fixed seven-second watchdog. Count command outcomes.

## Degraded operation

| Evidence | What to expect |
| --- | --- |
| Permanent Idle differs | Wait for verification before active RAM. Writes are rate-limited to one per minute. Restoring outstanding permanent verification starts a fresh cooldown. Owned hold maintenance can continue. |
| Feed-in reading unavailable | Required for initial setup. For an existing binding, `Control.tick` permits import and withholds export. A negative Idle is bounded to zero during cleanup. |
| Export price unavailable with price-based feed-in control enabled | Leave numeric feed-in and DC PV settings alone. Retain the last confirmed restriction and respect any tighter current limit, even while Off. A saved 0 W limit still bounds permanent Idle and RAM to 0 W for a configured −500 W Idle after restart. |
| Hold or DC PV verification fails | Inspect role warnings. A failed auxiliary command alone does not count toward the RAM watchdog. |
| Selected meter or phase unavailable with measured import limiting | Pause grid charging at bounded Idle. Recovery of usable input can resume the decision if no stop is latched. |
| Plan read fails | [Coordinator](../integration/coordinator.md) suppresses dispatch and retries restoration. This differs from a lost GX safety record. |

## Release and recovery

Follow the [operator troubleshooting guide](../../docs/troubleshooting.md) for the original installation. Reconnection allows safe cleanup to proceed. It cannot release the stop. [GXRuntime.release_stop](../../custom_components/victron_charge_control/victron/runtime.py) checks the current stop ID after flushing saves and verifies durable release. A changing blocker, pending cleanup or new stop can invalidate review. The [release action](../../docs/reference/actions.md#gx-control-actions) requires a direct administrator. Select a mode separately. Migration resume is a distinct action.

## Verification

- [Control tests](../../tests/test_gx_control.py) cover `test_first_healthy_sample_ends_grace_and_invalid_data_trips`, `test_busy_transport_cannot_extend_the_fifteen_second_soc_deadline` and `test_two_failed_windows_are_required_even_with_many_timer_ticks`.
- [Stop rehearsals](../../tests/test_gx_stop_rehearsal.py) compare uninterrupted and restarted cleanup in `test_negative_idle_cleanup_during_price_outage`. In `test_restored_cleanup_waits_for_ownership_and_rechecks_price`, price recovery alone cannot authorize a reset over another RAM override.
- [HA action tests](../../tests/test_gx_actions.py) include `test_release_form_cannot_clear_a_later_stop_with_the_same_reason`. [Meter tests](../../tests/test_grid_import_limit.py) include `test_stale_grid_pauses_and_identical_meter_report_resumes`.
