# Scheduling and fixed plans

Read this when Auto selects the wrong period, a dashboard edit affects the wrong hour or a recurring plan overwrites an edit. First identify whether the object in question is a source price period, a displayed segment, a scheduled interval or a recurring local hour.

## Identify a slot

[ScheduleSlot](../../custom_components/victron_charge_control/schedule.py) holds two UTC instants. `active_slot` includes the start and excludes the end. `local_hour_slots` expands both occurrences of a repeated local hour and skips a nonexistent hour. `hour_intervals` partitions the entire hour at source boundaries, including gaps.

In [coordinator.py](../../custom_components/victron_charge_control/coordinator.py), `set_slot_action` matches an offset-bearing instant to a current or future published priced segment and rechecks source coverage. `subtract_slots` preserves untouched portions of longer intervals. A whole-hour edit can cover both occurrences at a clock change. A single priced segment can target just one.

## Explain Auto selection

[calculate_auto_schedule](../../custom_components/victron_charge_control/planning.py) uses [native prices](pricing-and-tariffs.md) in each direction. With no unexpired intervals in either direction it returns `None` and the coordinator preserves the plan. With just one direction available the other selection can be empty.

1. Include the current period and all future periods. In [relative mode](../../docs/operating-guides/relative-auto-mode.md), compute the import maximum minus the charge delta and export minimum plus the discharge delta before exclusions. Charge at or below its threshold and discharge at or above its threshold. Only relative mode treats prices within `1e-9` ct/kWh of a threshold as equal. See `test_absolute_thresholds_do_not_use_relative_equality_tolerance` in the interval tests below.
2. Spend each duration budget on whole periods, including the full duration of a current period. Rank cheap imports and expensive exports first, breaking ties by earliest start. Skip periods touching any blocked local hour in that direction or overlapping base PV slots. [Blocked hours](../../docs/operating-guides/choose-a-control-mode.md#blocked-hours) filter Auto selection. Explicit slots, fixed plans and Force modes can use those hours.
3. Resolve overlaps **after** both selections. Absolute mode favors discharge and relative mode favors charge. The losing selection gets no replacement period.

## Preserve the base

In [the coordinator](../../custom_components/victron_charge_control/coordinator.py), distinguish the [template and effective schedule](../../docs/operating-guides/fixed-plans.md).

- `set_active_fixed_plan` applies a newly selected template to today and tomorrow. Reselecting the same plan does nothing. `set_fixed_plan_hour` saves edits without changing applied slots. Reactivation or a successful planning step applies the edited hours.
- `_record_schedule_edit` changes the underlying snapshot for touched intervals. The dated edit takes effect immediately and survives retraction. Reapplication can cover it again. Keep the base and applied slots together across [restart](../architecture/state-and-persistence.md).
- Deactivation and deletion of the active plan retract its hours. In Auto both also call `calculate_auto_schedule`. With usable prices, this can replace regular choices.

[Replan Hours](../../custom_components/victron_charge_control/text.py) appears as **Recalculation Hours** in the [card](../../docs/dashboard-card.md#settings). `_install_replan_listener` uses HA local time, initially 18:00. An empty list removes the listener. At each configured hour `_run_replan` recalculates Auto. Manual clears regular Charge and Discharge, retains unexpired manual PV slots and reapplies the active fixed plan. `clear_schedule` also clears PV and blocked hours before reapplying a fixed plan.

Keep `@callback` on [`_run_replan`](../../custom_components/victron_charge_control/coordinator.py). HA dispatches an unmarked synchronous listener to a worker thread. The listener must run on HA's event loop to queue the schedule save and refresh. Direct calls to the method bypass that dispatch.

## Verification

- [`test_replan_timer_publishes_and_restores_plan`](../../tests/test_price_intervals.py) sets Replan Hours through HA, dispatches the scheduled job and checks the published Auto and Manual plans before and after restart.
- [Price interval tests](../../tests/test_price_intervals.py) include `test_independent_forecasts_keep_native_budgets_and_resolve_overlaps`, `test_exact_fallback_occurrences_are_independently_editable`, `test_hour_compatibility_changes_both_fallback_occurrences` and `test_manual_reset_preserves_manual_pv_base_without_fixed_only_pv`.
- [Fixed plan tests](../../tests/test_fixed_plans.py) cover `test_editing_active_plan_does_not_replan`, `test_deactivate_restores_base`, `test_deactivate_in_auto_mode_recalculates` (without prices) and `test_clear_schedule_reapplies_active_plan`. Compare `test_recalculation_keeps_new_base_under_fixed_overlay` and `test_daily_edits_override_fixed_plan_immediately_in_schedule_and_display` in the interval tests above.
- [Coordinator tests](../../tests/test_coordinator.py) cover `test_replan_hours_default`, `test_set_replan_hours_empty_disables_listener` and `test_blocked_charging_hour_with_charge_override_returns_charge`.
