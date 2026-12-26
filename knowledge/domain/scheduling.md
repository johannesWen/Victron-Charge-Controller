# Scheduling and fixed plans

Read this when Auto selects the wrong period, a dashboard edit affects the wrong hour or a recurring plan overwrites an edit. First identify whether the object in question is a source price period, a displayed segment, a scheduled interval or a recurring local hour.

## Identify a slot

[ScheduleSlot](../../custom_components/victron_charge_control/schedule.py) holds two UTC instants. `active_slot` includes the start and excludes the end. `local_hour_slots` expands both occurrences of a repeated local hour and skips a nonexistent hour. `hour_intervals` partitions the entire hour at source boundaries, including gaps.

In [coordinator.py](../../custom_components/victron_charge_control/coordinator.py), `set_slot_action` matches an offset-bearing instant to a current or future published priced segment and rechecks source coverage. `subtract_slots` preserves untouched portions of longer intervals. A whole-hour edit can cover both occurrences at a clock change. A single priced segment can target just one.

## Explain Auto selection

[calculate_auto_schedule](../../custom_components/victron_charge_control/planning.py) uses [native prices](pricing-and-tariffs.md) in each direction. With no unexpired intervals in either direction it returns `None` and the coordinator preserves the plan. With just one direction available the other selection can be empty.

1. Include the current period and all future periods. In [relative mode](../../docs/operating-guides/relative-auto-mode.md), compute the import maximum minus the charge delta and export minimum plus the discharge delta before exclusions. Charge at or below its threshold and discharge at or above its threshold. Only relative mode treats prices within `1e-9` ct/kWh of a threshold as equal. See `test_absolute_thresholds_do_not_use_relative_equality_tolerance` in the interval tests below.
2. Spend each duration budget on whole periods, including the full duration of a current period. Rank cheap imports and expensive exports first, breaking ties by earliest start. Skip periods touching any blocked local hour in that direction or overlapping base PV slots. Blocked hours constrain Auto selection. Explicit slots can override them.
3. Resolve overlaps **after** both selections. Absolute mode favors discharge and relative mode favors charge. The losing selection gets no replacement period.

## Preserve the base

`_apply_fixed_plan` overlays [recurring local hours](../../docs/operating-guides/fixed-plans.md) for today and tomorrow. `_record_schedule_edit` updates touched parts of the underlying snapshot so a daily change takes effect immediately and survives retraction. Reapplying a fixed plan can cover it again. Keep the base and applied slots together across [restart](../architecture/state-and-persistence.md).

At configured replan hours, `_run_replan` recalculates Auto. Manual clears regular Charge and Discharge, retains unexpired manual PV slots and reapplies the active fixed plan. `clear_schedule` also clears PV and blocked hours before reapplying a fixed plan.

## Verification

- [Price interval tests](../../tests/test_price_intervals.py) include `test_independent_forecasts_keep_native_budgets_and_resolve_overlaps`, `test_exact_fallback_occurrences_are_independently_editable`, `test_hour_compatibility_changes_both_fallback_occurrences` and `test_manual_reset_preserves_manual_pv_base_without_fixed_only_pv`.
- [Fixed plan tests](../../tests/test_fixed_plans.py) cover `test_deactivate_restores_base` and `test_clear_schedule_reapplies_active_plan`.
