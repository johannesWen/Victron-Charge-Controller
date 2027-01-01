# Grid setpoints and power limits

Read this when requested watts, applied limits and measured power differ. Positive grid watts mean import and negative mean export. The [setpoint reference](../../docs/reference/grid-setpoints.md) has worked meter examples. A net target cannot guarantee actual household import during a load change.

## Trace the calculation

Start with `_step_decide` and `_compute_setpoint` in [coordinator.py](../../custom_components/victron_charge_control/coordinator.py), then inspect [compute_setpoint](../../custom_components/victron_charge_control/decision.py). Capture `calculation` and `limits` to distinguish a changed input from clipping.

| Published action | Starting grid target before compensation |
| --- | --- |
| Idle | Idle Setpoint |
| Charge | Charge Power |
| PV Charge | `share * idle - (1 - share) * surplus` with share expressed as a fraction |
| Full Discharge | `-(Discharge Power + surplus)` |
| Solar-only Discharge | `-surplus` |

- Grid Consumer normally adds the [instantaneous shortfall](solar-and-forecasts.md), including in active Idle.
- For Charge and full Discharge, battery feedback replaces surplus and consumer compensation with `signed setting + grid - battery`. Check `feedback_source` for measured grid versus the successful command baseline. `_sample_battery_feedback` screens for fresh, settled reports and pair skew. Require each report to be newer than its last consumed sample and at least five seconds after the baseline changed. Paired reports must be within twelve seconds of each other. A delayed echo must never become a new correction.
- With Measured Grid Import Limit, Charge can use a current grid and battery pair or fall back to site load plus the charge request or a held target. Follow `_update_grid_import_limit`, `_SiteLoad.observe_ramp` and `_record_site_command`. Meter movement toward an earlier command may still be inverter response. Counting it as new demand can repeatedly increase the request. Missing meter or exhausted headroom pauses charging at bounded Idle. Ambiguous battery contribution can leave the allowance unknown.

## Trace asynchronous charge reports

- For native three-phase control, `_batch_phase` collects distinct phase paths for up to 100 ms from the first report. The limiter can reuse the preceding valid total while the burst is incomplete. `_sample_battery_feedback` waits to consume an interleaved battery reading. A missing phase bypasses the wait. With limiting enabled, a mixed sum at or above the ceiling triggers an immediate check for exhausted headroom using the rise from the preceding total and the lower load estimate. It can pause charging but cannot seed an increase or a feedback pair. Only a completed or timed-out batch can clear that pause. Raw telemetry and the GX watchdog continue per report.
- During measured charging, `_paired_load` records grid minus battery from an accepted pair. Its 12-second window starts at the older report. Repeating a policy tick cannot extend it. `_set_paired_load` schedules a decision just after expiry even if both meters go quiet. If inverter movement is ambiguous, `_SiteLoad.charge_target` can retain positive compensation up to the smaller of the held offset and this estimate, subject to the current load range. The allowance can still be unknown.
- For a small positive-target adjustment within deadband, `_dispatch` can refresh the confirmed positive command unchanged during this window. Before the first pair or after expiry, a small changed write can receive the same treatment if both sensors have updated since the change and neither reading is older than five seconds at the decision. A fresh pair, a forced edit, a pause or the ceiling still takes priority. [Control.confirmed_ram_target](../../custom_components/victron_charge_control/victron/control.py) preserves the established value while an identical refresh awaits verification. It does not acknowledge the new write. Compare the calculated target with RAM sends separately. Missing power, failed writes and expired pairs must not extend this behavior.

## Distinguish the limits

[Number entities](../../custom_components/victron_charge_control/number.py) bound restored and edited settings using entry options, with a separate symmetric Idle range. For active control, apply reduced export protection before clamping to Min and Max Grid Setpoint. The reduced limit is a nonnegative magnitude. Apply a floor of `-reduced_max_grid_feed_in` to PV Charge, Discharge and feedback or meter-controlled Charge. Zero suppresses export in those requests.

`SetpointSettings.is_reduced` compares the [export price](pricing-and-tariffs.md) strictly below the threshold. On price loss trace `price_unavailable` into [GX control](../../custom_components/victron_charge_control/victron/control.py) to check retained restrictions. A false reduced flag alone cannot authorize export.

Check `_dispatch` for deadband bypasses and the distinction between permanent Idle and temporary RAM. Off can display the configured Idle value while [cleanup](../integration/gx-control.md#ownership-and-off) uses bounded limits. Disabling price control stops new price-based adjustments. A `default` policy state can coexist with an observed 0 W limit. See [the operator check](../../docs/reference/grid-setpoints.md#grid-and-feed-in-limits) and `test_disabling_feed_in_control_leaves_reduced_gx_limit` in [HA replay](../../tests/test_gx_replay.py).

## Verification

- [Power limits](../../tests/test_power_limits.py) cover invalid writes and restored bounds. [Calculation tests](../../tests/test_setpoint_calculation.py) reconcile signed contributions with the final target.
- [Battery feedback](../../tests/test_battery_feedback.py) covers saturation and recovery. [Paired feedback](../../tests/test_grid_power_feedback.py) includes `test_reports_straddling_changed_setpoint_clear_correction`.
- [Charge stability](../../tests/test_charge_stability.py) covers phase bursts, delayed inverter motion, unchanged refreshes and interruption of compensation.
- [Meter limiting](../../tests/test_grid_import_limit.py) includes `test_unknown_load_stays_paused_when_meter_returns_at_the_ceiling`. [GX policy](../../tests/test_gx_policy.py) covers `test_export_price_outage_cannot_relax_a_confirmed_clamp`.
