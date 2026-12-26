# SOC recovery

Read this when grid charging starts outside the plan, resumes after a restart or stays paused after a GX reading returns. Recovery follows the live GX minimum SOC. The controller's own Min SOC governs [discharge protection](soc-protection.md).

## Trace one recovery

Start in [coordinator.py](../../custom_components/victron_charge_control/coordinator.py) at `_soc_readings`, `_recovery_intent` and `_recovery_target`. GX recovery must be enabled. With Charge Allowed in Auto or Manual, a deficit of **at least** the configured start offset below the GX minimum starts recovery. The target is the smaller of Max SOC and the live GX minimum plus the target offset. Completion at or above target wins. Preserve decimal arithmetic at fractional thresholds.

Between these boundaries, `None` from `_recovery_intent` means retain the prior intent. Two systems at the same SOC can legitimately differ after restart. [ActionDemand](../../custom_components/victron_charge_control/decision.py) gives recovery priority without editing slots. On completion the slot active **now** becomes relevant again.

| Interruption | What to check |
| --- | --- |
| Missing GX minimum | With no unfinished recovery, ordinary control remains available. During recovery, suppress PV Charge and Discharge while still allowing an independent regular Charge slot. |
| Missing battery SOC | No eligible action. Check the watchdog and re-enable path before expecting recovery to resume. |
| No grid headroom or missing required meter | [Meter limiting](grid-setpoints.md) can publish Idle while preserving the target and permission. |
| Explicit operator edit | Off, Force Discharge or switching off Charge Allowed request cancellation. Inspect `async_refresh_operator_control` and [switch.py](../../custom_components/victron_charge_control/switch.py). Force Charge selects its own request. |

## Restore without skipping a cutoff

`_RecoveryCheckpoint` stores intent and any inherited Max SOC stop with the [plan](../architecture/state-and-persistence.md). Cancellation can leave a separate `max_soc_stop`. Preserve the distinction between `paused_by_max_soc` and `awaiting_restart`, where the upper latch released but the request still needs confirmation.

While the plan is unread, `_SocObservations` tracks candidate charging intervals for both possible saved intents. `_restore_recovery` merges observations in order. A slot first supplied by the restored plan cannot borrow elapsed confirmation from an unrelated request. Preserve the special case for Off while awaiting a migration choice.

## Verification

Use [test_soc_recovery.py](../../tests/test_soc_recovery.py) to exercise transitions across updates.

- `test_decimal_gx_minimum_starts_at_the_exact_default_offset` checks equality. `test_offset_boundary_and_live_gx_target_change` moves the target.
- `test_unavailable_gx_blocks_export_until_live_target_is_reached` and `test_meter_pauses_recovery_without_losing_live_target_or_charge_permission` distinguish pauses.
- `test_store_read_merges_interleaved_measurements_and_operator_edits` and `test_operator_cancellation_survives_immediate_reenable_and_restart` cover races.
