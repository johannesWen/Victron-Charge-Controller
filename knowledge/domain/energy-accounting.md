# Energy and cost accounting

Read this for jumps after a meter replacement, missing costs during a price outage or unexpected revenue at negative prices. Start from the cumulative import and export counters in kWh. Instantaneous grid power and requested setpoints do not enter these totals.

## Reconstruct a meter update

[_read_meter_delta](../../custom_components/victron_charge_control/coordinator.py) chooses a Home Assistant kWh counter independently for each direction, falling back to GX for an unconfigured direction. A configured but unavailable external counter leaves that direction pending.

[read_meter_delta](../../custom_components/victron_charge_control/energy.py) establishes the first valid baseline without billing it. A lower nonnegative reading resets the baseline. Unchanged, negative, nonfinite or missing readings leave the previous baseline in place. Only a positive difference advances the energy total.

`accumulate_cost_tracking` values the delta at the current [effective tariff](pricing-and-tariffs.md) in EUR/kWh. Positive import prices add cost and positive export prices add revenue. Negative prices reverse the monetary destination. For example, importing 2 kWh at −0.05 EUR/kWh adds 2 kWh of import and 0.10 EUR of revenue.

Missing prices still allow the energy counter and baseline to advance. Later prices cannot backfill that delta. A missing **meter** instead postpones measurement until the next valid reading. The entire increase then uses the applicable rate at that update. See [cost and energy tracking](../../docs/operating-guides/cost-and-energy-tracking.md).

## Check identity before restoring

[VictronCCBaseRestoreSensor._restore_baselines](../../custom_components/victron_charge_control/sensor.py) compares saved and current meter sources separately. Native identity incorporates both installation and GX meter. Preserve historical totals while rebasing only the changed direction. A report during reconfiguration still belongs to the old runtime. Check `restore_cost_state` and `restore_energy_state` alongside the sensor attributes when investigating a reload.

## Verification

- [Meter history](../../tests/test_gx_history.py) includes `test_external_meter_replacement_rebases_only_changed_direction` and `test_last_report_before_unload_keeps_original_meter_identity`.
- [Accounting tests](../../tests/test_coordinator.py) cover `test_signed_prices_apply_to_consumption_and_feed_in` and `test_negative_delta_rebaselines_without_cost`.
- [Tariff tests](../../tests/test_tariffs.py) include `test_bad_price_keeps_energy_deltas_without_reusing_or_backfilling_rates`.
