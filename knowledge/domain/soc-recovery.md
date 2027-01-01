# SOC recovery

Read this when grid charging starts outside the plan, resumes after a restart or stays paused after a GX reading returns. Recovery follows the live GX minimum SOC. The controller's own Min SOC governs [discharge protection](soc-protection.md).

## Trace one recovery

Start in [coordinator.py](../../custom_components/victron_charge_control/coordinator.py) at `_soc_readings`, `_recovery_intent` and `_recovery_target`. GX recovery must be enabled. With Charge Allowed in Auto or Manual, a deficit of **at least** the configured start offset below the GX minimum starts recovery. The target is the smaller of Max SOC and the live GX minimum plus the target offset. Completion at or above target wins. Preserve decimal arithmetic at fractional thresholds.

Between these boundaries, `None` from `_recovery_intent` means retain the prior intent. Two systems at the same SOC can legitimately differ after restart. [ActionDemand](../../custom_components/victron_charge_control/decision.py) gives recovery priority without editing slots. On completion the slot active **now** becomes relevant again.

The [operator example](../../docs/operating-guides/choose-a-control-mode.md#soc-recovery) uses a configured minimum of 20% and the [default offsets](../../custom_components/victron_charge_control/const.py). Without a prior request, 18.1% stays outside recovery. At 18% it starts even with no Charge slot or an active Discharge slot. With Max SOC above 21%, recovery continues through 20% and completes at 21%.

| Interruption | What to check |
| --- | --- |
| Missing GX minimum | With no unfinished recovery, ordinary control remains available. During recovery, suppress PV Charge and Discharge while still allowing an independent regular Charge slot. |
| Missing battery SOC | No eligible action. Check the watchdog and re-enable path before expecting recovery to resume. |
| No grid headroom or missing required meter | [Meter limiting](grid-setpoints.md) can publish Idle while preserving the target and permission. |
| Explicit operator edit | Off, Force Discharge or switching off Charge Allowed request cancellation. Inspect `async_refresh_operator_control` and [switch.py](../../custom_components/victron_charge_control/switch.py). Force Charge selects its own request. |

## Restore without skipping a cutoff

`_RecoveryCheckpoint` stores intent and any inherited Max SOC stop with the [plan](../architecture/state-and-persistence.md). Cancellation can leave a separate `max_soc_stop`. Preserve the distinction between `paused_by_max_soc` and `awaiting_restart`, where the upper latch released but the request still needs confirmation.

While the plan is unread, `_SocObservations` tracks candidate charging intervals for both possible saved intents. `_restore_recovery` merges observations in order. A slot first supplied by the restored plan cannot borrow elapsed confirmation from an unrelated request. Preserve the special case for Off while awaiting a migration choice.

`gx_replay_soc` checks the age of both readings at each receipt. Use only a minimum and SOC that were fresh together in the same session. For example, a 16-second-old SOC of 18% cannot start recovery when the 20% minimum first arrives. See `test_restore_cannot_start_recovery_from_soc_expired_before_the_minimum` in [HA replay](../../tests/test_gx_soc_replay.py).

After a Max SOC release, recovery needs continuous eligibility through the restart interval. The selected minimum remains usable at exactly 120 seconds. If it expires, `_observe_minimum_report` accounts for the gap before accepting the next minimum, even if no SOC report arrived during the outage. With fresh SOC, an independent regular Charge slot can keep its own eligibility throughout the gap.

In `test_reconnect_can_complete_recovery_at_an_intermediate_minimum`, a temporary minimum of 18% makes 19% the target. Reaching it completes recovery even if the minimum then returns to 20%. At 19%, recovery cannot start again until the deficit reaches two points with the default settings.

## Verification

- `test_recovery_reconnect_during_plan_restore` in [HA replay](../../tests/test_gx_soc_replay.py) replaces a session during a plan read. It checks recovery start, completion, Max SOC and a release that still needs confirmation. Pairing the old SOC of 19% with a new minimum of 21% would create a spurious request.
- [HA replay](../../tests/test_gx_soc_replay.py) checks both report orders and the 120-second boundary in `test_restored_recovery_confirms_across_minimum_refresh`. In `test_live_recovery_requires_continuous_minimum_or_regular_charge`, a recovery-only request still waits at 29 seconds after refresh and qualifies at 30. A continuous regular Charge slot keeps the original timer.

Use [test_soc_recovery.py](../../tests/test_soc_recovery.py) to exercise transitions across updates.

- `test_recovery_with_no_saved_offset_charges_one_point_above_the_live_minimum` and `test_recovery_preempts_and_resumes_the_current_slot` exercise the example. `test_buffer_uses_available_room_below_live_max_soc` checks the cap.
- `test_decimal_gx_minimum_starts_at_the_exact_default_offset` checks equality. `test_offset_boundary_and_live_gx_target_change` moves the target.
- `test_unavailable_gx_blocks_export_until_live_target_is_reached` and `test_meter_pauses_recovery_without_losing_live_target_or_charge_permission` distinguish pauses.
- `test_store_read_merges_interleaved_measurements_and_operator_edits` and `test_operator_cancellation_survives_immediate_reenable_and_restart` cover races.
