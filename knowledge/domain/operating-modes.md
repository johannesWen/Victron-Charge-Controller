# Operating modes and action selection

Read this when a selected mode, the active slot, Desired Action and observed power disagree. The [operator guide](../../docs/operating-guides/choose-a-control-mode.md) explains the choices. Use the [control cycle](../architecture/control-cycle.md) to trace the first point where the expected request disappears.

## From selection to dispatch

1. Follow [the mode selector](../../custom_components/victron_charge_control/select.py) into [coordinator.py](../../custom_components/victron_charge_control/coordinator.py). `async_set_mode` checks migration, first activation, readiness, plan availability and outstanding cleanup. Entering Auto normally recalculates. Reselecting Auto, restoring a plan and the one-time migration resume preserve existing edits.
2. Inspect `_action_demand` at the instant in question. Auto and Manual both execute the [current schedule](scheduling.md). Charge Allowed and Discharge Allowed gate their respective regular slots. PV Charge needs a configured surplus source and works independently of Charge Allowed. Force modes request their direction directly and preserve the switches for later use.
3. [ActionDemand.evaluate](../../custom_components/victron_charge_control/decision.py) applies [SOC protection](soc-protection.md). In scheduled modes, [recovery](soc-recovery.md) takes priority, followed by eligible PV Charge, Charge and Discharge. A blocked recovery request cannot fall through to export.
4. `_publish_demand` compares the old and new controls against the same sample. An effective operator change can take effect immediately. Unrelated edits must preserve a pending sensor confirmation. Check `resolve_published_action` and the pending timestamp before changing timing.
5. `_step_decide` computes [watts](grid-setpoints.md) from the published action. `_dispatch` can still show Idle for a meter pause or switch Off if [GX control](../../custom_components/victron_charge_control/victron/control.py) rejects selection.

## Independent effects

Idle in an active mode can include Grid Consumer compensation. Off ends active refreshes and requests cleanup while planning data and metering remain available. Neither implies zero measured power.

[Disable Discharge](../../docs/operating-guides/disable-discharge.md) is a separate hold. Inspect `hold` in `_dispatch`. It follows Force Charge or an active regular charging window without an overlapping PV slot in Auto or Manual. A Max SOC pause can leave the hold in place. Recovery alone creates no such window.

## Verification

- [Mode edits](../../tests/test_next_tick.py) cover `test_permission_edit_during_force_governs_return_to_schedule` and `test_reselect_auto_preserves_active_override_and_soc_confirmation`.
- [Boundary tests](../../tests/test_next_tick_boundaries.py) replace a slot during a write and exercise a restored mode waiting for usable SOC.
- [Hold tests](../../tests/test_disable_discharge.py) include `test_quarter_boundary_releases_hold` and `test_external_hold_is_never_claimed_or_released`.
