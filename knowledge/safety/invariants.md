# Control safety invariants

Read this before changing any path that can select a mode, alter a schedule, calculate power or write to the GX. Trace the [control cycle](../architecture/control-cycle.md) through the hardware boundary even for a UI-only edit that changes a setting.

## Preserve the protection decision

- A plan or Force mode supplies demand. [ActionDemand.evaluate](../../custom_components/victron_charge_control/decision.py) still requires usable SOC and applies [SOC protection](../domain/soc-protection.md). Keep the upper charge latch, lower discharge cutoff and solar-only stage independent. A missing reading cannot clear a latch. A protective stop must interrupt pending confirmation and active RAM verification.
- Preserve crossings in report order, including while Off and during restore. Replacing a sequence with its last value loses a brief cutoff. Pair SOC and the configured minimum only when both were fresh together in the same validated session. A minimum that expires between SOC reports interrupts recovery-only restart confirmation. Keep historical cutoffs separate from the current evidence required for dispatch. Check [reconnect and restore replay](../../tests/test_gx_soc_replay.py) for unexpected intermediate requests. [SOC recovery](../domain/soc-recovery.md) also obeys Max SOC. An unread plan can contain an unfinished stop, so [the coordinator](../../custom_components/victron_charge_control/coordinator.py) withholds dispatch on a failed plan load.
- Normal restarts preserve stored schedules. Keep platform restore callbacks from saving defaults over the plan. Explicit replanning and a migration resume have different consequences for [stored state](../architecture/state-and-persistence.md).

## Preserve limits at the writer

- [Grid setpoints](../domain/grid-setpoints.md) are net watts. Positive requests import and negative requests export. Preserve operator settings when device capability temporarily falls. Apply active limits, the confirmed export restriction and the device step to the effective target. Grid bounds must admit zero. Even negative Idle needs a safe export limit.
- With price control enabled and the export price unavailable, enforce the saved restriction and any tighter verified GX limit before **every** export request. This includes permanent Idle and the RAM reset on the first [cleanup tick after restore](../integration/gx-control.md#ownership-and-off). Withhold export without a verified GX limit. Preserve the configured Idle value.
- Keep permanent Idle as the fallback. Routine targets use temporary RAM. A deadband must yield to protection and tighter limits. Keep the periodic RAM write due even when [paired charging](../domain/grid-setpoints.md#trace-asynchronous-charge-reports) repeats a confirmed value while feedback settles. Actual site import can still exceed the requested ceiling. [Measured import limiting](../../docs/reference/grid-setpoints.md#measured-grid-import-limit) depends on fresh meter evidence.
- Keep [GX control](../integration/gx-control.md) as the sole writer. Verify current session, selected service instances, ESS guards and ownership before writing, including after any wait. A matching readback cannot identify the writer or establish battery power.

## Preserve obligations across interruption

[Control](../../custom_components/victron_charge_control/victron/control.py) records active RAM and hold obligations before issuing those requests. Selecting Off ends active refreshes. It can still require verified cleanup on the original targets. Keep cleanup pending when authority is uncertain. A stop remains latched across restart and reconnect. Release leaves the mode Off.

Consult [failure modes](failure-modes.md) for what may continue under degraded inputs. Use the [change checklist](change-checklist.md) to turn each affected rule into a regression case.

## Verification

Trace `test_soc_reduction_preempts_ram_verification` in [RAM tests](../../tests/test_ram_setpoint.py), `test_negative_idle_obeys_verified_feed_in_through_off` in [GX control](../../tests/test_gx_control.py) and `test_entry_rebind_cannot_transfer_cleanup_to_another_actuator` in [HA actions](../../tests/test_gx_actions.py).
