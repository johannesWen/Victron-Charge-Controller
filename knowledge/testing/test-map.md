# Test map

Use this when deciding which checks to run or where a regression belongs.
Follow the relevant row across to the observable effect. For setup see
[development environment](../development/environment.md). For fixtures,
restart races and reproductions see [test strategy](strategy.md).

## Control and planning

Class names below refer to [coordinator tests](../../tests/test_coordinator.py).
Use the [safety checklist](../safety/change-checklist.md) for fault cases.

| Changed behavior | Focused checks | Also verify |
| --- | --- | --- |
| Mode, permissions and timing | `TestDetermineAction`, `TestActionDebounce`, [next tick](../../tests/test_next_tick.py) | [Pending edits](../../tests/test_next_tick_boundaries.py) during a write or before usable SOC |
| SOC protection | `TestSOCHysteresis`, [discharge stages](../../tests/test_discharge_stages.py) | [Recovery](../../tests/test_soc_recovery.py) after restart, [Min SOC replay](../../tests/test_gx_replay.py) and [Max SOC and recovery replay](../../tests/test_gx_soc_replay.py) during reconnect and restore |
| Recovery after a minimum refresh | [HA replay](../../tests/test_gx_soc_replay.py) covers `test_restored_recovery_confirms_across_minimum_refresh` at 120 and 121 seconds | `test_live_recovery_requires_continuous_minimum_or_regular_charge` compares the 30-second restart interval with and without a regular Charge slot |
| Signed target and caps | `TestComputeSetpoint`, [calculation](../../tests/test_setpoint_calculation.py), [number ranges](../../tests/test_power_limits.py) | [Device caps](../../tests/test_gx_policy.py) preserve requested power |
| Feedback and measured import | [Battery](../../tests/test_battery_feedback.py), [paired reports](../../tests/test_grid_power_feedback.py), [import ceiling](../../tests/test_grid_import_limit.py), [charge stability](../../tests/test_charge_stability.py) | Repeated values, stale readings, missing phase and recovery |
| Solar and export | `TestSolarSurplus`, `TestPVCharging`, `TestGridFeedInControl`, [Grid Consumer](../../tests/test_grid_consumer.py) | [HA replay](../../tests/test_gx_replay.py) covers price recovery and `test_disabling_feed_in_control_leaves_reduced_gx_limit` |
| Restored export restrictions | [Stop rehearsals](../../tests/test_gx_stop_rehearsal.py) cover `test_negative_idle_cleanup_during_price_outage` and `test_restored_idle_uses_tighter_verified_limit` | Check every permanent and RAM write, including before the first active mode. Exercise ownership and price recovery in `test_restored_cleanup_waits_for_ownership_and_rechecks_price`. |
| RAM, hold and watchdog | [Idle and refresh](../../tests/test_ram_setpoint.py), [disable discharge](../../tests/test_disable_discharge.py), [GX control](../../tests/test_gx_control.py) | [Stop rehearsal](../../tests/test_gx_stop_rehearsal.py) for guarded restart and separate resume |
| Schedule and replan | [Intervals](../../tests/test_price_intervals.py), [fixed overlays](../../tests/test_fixed_plans.py), `TestReplanHours` | `test_replan_timer_publishes_and_restores_plan` checks HA timer dispatch and restart. Also cover `test_exact_fallback_occurrences_are_independently_editable` and `TestSetupRaceWithTextEntityRestore`. |
| Plan and Mode help | [Rendered help tests](../../frontend/test/overview-card.test.mjs) open Mode, Charge Allowed, Recalculation Hours, Plan and the active template | Verify [fixed plan edits and reapplication](../domain/scheduling.md#verification) and [SOC Recovery boundaries](../domain/soc-recovery.md#verification) against the examples |
| Prices and accounting | [Formula validation](../../tests/test_price_formula.py), [directional tariffs](../../tests/test_tariffs.py), `TestCostTracking` | [Meter replacement](../../tests/test_gx_history.py) and missing rates across reload |

## Home Assistant and the card

| Changed behavior | Focused checks | Also verify |
| --- | --- | --- |
| Setup and upgrade | [Lifecycle](../../tests/test_init.py), [setup defaults](../../tests/test_config_flow.py), [migration](../../tests/test_gx_migration.py) | [Repairs and actions](../../tests/test_gx_actions.py) leave control Off until deliberate selection |
| GX service selection | [test_review_pins_unique_instances_and_explains_optional_capabilities](../../tests/test_gx_flow.py), [test_multiple_candidates_require_independent_selection](../../tests/test_gx_flow.py) | [test_new_candidate_before_submit_requires_review](../../tests/test_gx_flow.py), [test_reconfigure_keeps_explicit_meter_when_another_appears_at_save](../../tests/test_gx_flow.py) and [test_late_candidate_keeps_explicit_choices_and_draft_settings](../../tests/test_gx_flow.py) |
| Final GX review | [HA forms](../../tests/test_gx_actions.py) cover `test_confirm_refreshes_ess_and_grid_after_input_steps`, `test_new_ess_conflict_at_save_requires_review_before_monitoring` and `test_mode_change_during_confirmation_requires_review` | [Same-target Force Charge reload](../../tests/test_gx_replay.py) and [test_migration_finishes_off_and_requires_deliberate_force_confirmation](../../tests/test_gx_migration.py) |
| GX discovery, pairing, session or command | [Protocol suites and simulator](gx-simulator.md), [HA flow](../../tests/test_gx_flow.py) | [Telemetry](../../tests/test_gx_telemetry.py) through disconnected channels and disabled mirrors |
| GX phase sum | [Session tests](../../dev/gx/tests/test_session.py) cover `test_grid_only_uses_all_confirmed_fresh_phases_and_preserves_receipt_age` | [Oldest phase expiry, L2 loss, count mismatch through refresh and recovery](gx-simulator.md#reproduce-a-phase-mismatch) with an independent meter |
| Services, entities and status | [Handlers](../../tests/test_services.py), [entities](../../tests/test_entities.py), [status and privacy](../../tests/test_gx_diagnostics.py) | [Overview and controls](../../frontend/test/overview-card.test.mjs) with missing data or permissions |
| Card header | [Header tests](../../frontend/test/overview-card.test.mjs) cover all five titles, active requests, reduced feed-in and Off | [Dashboard controls](../../frontend/test/dashboard-controls.browser.html) check live values, focus and narrow widths. [Controller messages](../../frontend/test/controller-messages.browser.html) check unavailable values and independent alerts. |
| Forecast | [Provider](../../tests/test_forecast.py), `TestForecastLifecycle`, [WebSocket](../../tests/test_websocket_api.py) | [Forecast helpers](../../frontend/test/solar-forecast.test.mjs) and [Plan](../../frontend/test/solar-card.test.mjs) on unavailable input |
| Grid Setpoint | [Overview tests](../../frontend/test/overview-card.test.mjs) cover signed HA targets, live calculation terms and both battery feedback sources | [Dashboard controls fixture](../../frontend/test/dashboard-controls.browser.html) checks watts, zero, unavailable data and narrow layouts |
| Plan legend | [Plan tests](../../frontend/test/solar-card.test.mjs) include `the Today row keeps the legend available when only tomorrow has prices` and `PV view renders accessible forecasts on both days without prices or editable actions` | [Dashboard controls fixture](../../frontend/test/dashboard-controls.browser.html) uses `reconnect` while Grid Setpoint help or either legend is open, then checks modal reopening, dismissal and button focus |
| Card routing and rendering | [Views](../../frontend/test/view.test.mjs), [update filtering](../../frontend/test/plan-performance.test.mjs) | [Registration](../../tests/test_card_registration.py) and browser checks below |

## Diagnostics and tooling

| Changed behavior | Focused checks | Also verify |
| --- | --- | --- |
| Observation | [Measurements](../../tests/test_measurements.py), [decisions](../../tests/test_recorded_decisions.py), [command evidence](../../tests/test_gx_recording.py) | [Traffic comparison](../../tests/test_diagnostics_control.py) during recording, export and writer stalls |
| Capture and restart | [Recording](../../tests/test_recording.py), [ring](../../tests/test_recent_history.py), [incidents](../../tests/test_incidents.py) | [Retention and gaps](../../tests/test_recording_storage.py), [opt-in entities](../../tests/test_recording_entities.py) |
| Inspection and sharing | [Charts](../../tests/test_recording_chart.py), [analysis](../../tests/test_recording_analysis.py) | [Export](../../tests/test_recording_export.py) authorization, privacy and clipped context |
| Development fixtures | [Bootstrap](../../tests/test_dev_bootstrap.py), [prices](../../tests/test_dev_prices.py), [forecast](../../tests/test_dev_forecast.py) | [Provider install](../../tests/test_dev_solcast_install.py) preserves existing data |
| Release | [Package](../../tests/test_release_package.py), [workflow](../../tests/test_release_workflow.py) | [Candidate and stable notes](../development/ci-and-release.md#preview-the-upgrade-notes) and [backup, interruption and rollback](../../dev/gx/rehearsal.md#backup-interruption-and-rollback) |

## Verification

Run focused pytest selections from the repository root. For example, to
check a hysteresis change through the broker, run

```sh
python -m pytest -q -rs tests/test_coordinator.py::TestSOCHysteresis tests/test_discharge_stages.py
python -m pytest -q -rs tests/test_gx_replay.py::test_solar_only_release_after_min_soc
```

Check skips. For integration-wide work follow [repository checks](../../AGENTS.md).
[Default discovery](../../pytest.ini) covers `tests/`. Run the
[standalone protocol suite](gx-simulator.md) separately for transport changes.

From [frontend](../../frontend/package.json) run `npm test` and `npm run build`.
Node selects `*.test.mjs` only. To exercise Lit in a browser, serve the
repository root on loopback after building and open the affected fixture for
[switches, sliders and narrow layouts](../../frontend/test/dashboard-controls.browser.html),
[controller messages](../../frontend/test/controller-messages.browser.html),
[Plan updates](../../frontend/test/plan-performance.browser.html),
[threshold drag](../../frontend/test/threshold-drag.browser.html) or
[recording charts](../../frontend/test/recording-chart.browser.html).
Check its reported assertions against the rebuilt bundle.
For knowledge changes follow the [quick audit](../maintenance/audit.md#quick).
