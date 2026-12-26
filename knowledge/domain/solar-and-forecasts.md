# Solar surplus and forecasts

Read this when PV Charge, solar-only discharge, Grid Consumer or the forecast view gives an unexpected value. The controller uses two different views of measured surplus. Solcast provides independent forecast diagnostics.

## Identify which watts changed

- [sample_solar_surplus](../../custom_components/victron_charge_control/solar.py) trims samples older than 15 elapsed minutes, including across daylight saving transitions. It clamps negative readings to zero and skips invalid samples. During an outage the arithmetic mean can remain positive until the last sample expires. [compute_setpoint](../../custom_components/victron_charge_control/decision.py) treats an absent or invalid mean as zero surplus.
- [PV Charge and solar-only discharge](../../docs/operating-guides/battery-and-solar-control.md) use that mean. A configured source enables the PV slot and changes [discharge thresholds](soc-protection.md). An empty sample window and removing the source have different effects.
- [Grid Consumer](../../docs/operating-guides/grid-consumer.md) uses instantaneous solar watts in `_grid_consumer_requested_offset` in [coordinator.py](../../custom_components/victron_charge_control/coordinator.py). Missing, invalid or non-W surplus leaves the full load request. Check the pending batch and current source when an offset seems late. [Feedback](grid-setpoints.md) can replace this adjustment.

## Diagnose the forecast independently

[SolcastForecastCoordinator](../../custom_components/victron_charge_control/forecast.py) reads the cached `query_forecast_data` action. Check for one loaded source, an enabled update timestamp owned by that entry and a fresh reading no older than 36 hours. A retained diagnostic timestamp cannot establish freshness for a failed read.

`_parse_intervals` consumes half-hour mean kW values. `ForecastInterval.energy_kwh` integrates over elapsed duration. The required horizon runs from now through the end of tomorrow in Home Assistant local time. At a gap, diagnostics can retain continuous coverage up to the gap while the usable interval list is empty. Keep forecast setup behind control restoration and isolate failures from battery decisions. See [Solcast forecasts](../../docs/operating-guides/solcast-forecasts.md).

## Verification

- [Sampling tests](../../tests/test_coordinator.py) include `test_invalid_readings_expire_only_old_samples` and `test_forecast_option_and_failure_leave_charging_unchanged`.
- [Consumer tests](../../tests/test_grid_consumer.py) exercise `test_instantaneous_solar_shortfall` and `test_expiry_rereads_solar_without_event`.
- [Forecast tests](../../tests/test_forecast.py) cover `test_vienna_dst_horizons_and_energy` and `test_missing_freshness_does_not_reuse_diagnostic_timestamp`.
