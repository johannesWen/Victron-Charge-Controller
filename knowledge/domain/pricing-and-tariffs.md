# Pricing and tariffs

Read this when market readings, scheduled prices, export limits or History totals disagree. Find the affected direction first. In [coordinator.py](../../custom_components/victron_charge_control/coordinator.py), `_configured_tariffs` defaults export to the import market entity. Each direction has its own formula even when both use the same entity.

## Follow the value and unit

| Consumer | Price path |
| --- | --- |
| Auto | [EpexSource.intervals](../../custom_components/victron_charge_control/epex.py) produces effective ct/kWh periods for [planning](scheduling.md). |
| Reduced feed-in | `_get_current_price_ct` reads the current effective **export** price for [grid limits](grid-setpoints.md). |
| Cost and revenue | `_step_load_epex_view` converts current effective buy and sell rates to EUR/kWh for [meter deltas](energy-accounting.md). |
| Display | [CurrentPriceSensor](../../custom_components/victron_charge_control/sensor.py) exposes the market reading. `price_timeline` splits effective prices at civil-day and schedule boundaries. |

`normalize_price_intervals` accepts offset-bearing, quarter-aligned 15- or 60-minute source periods. It collapses exact duplicates, rejects conflicting overlaps and bounds inferred ends by cadence. Preserve gaps. Splitting a display row must leave the planner's duration budget unchanged.

[Formula validation](../../custom_components/victron_charge_control/tariffs.py) also handles legacy fixed decimal rates. [parse_formula](../../custom_components/victron_charge_control/price_formula.py) accepts bounded arithmetic over numbers and `price` in ct/kWh. An empty formula uses the market rate. Undefined arithmetic yields a missing result. A constant can supply a current rate during an outage, but a constant alone supplies no future timestamps. See [operator examples](../../docs/operating-guides/epex-price-formulas.md).

## Recover interrupted edits

Follow `async_set_tariff`, `_prepare_tariff_replan` and `_async_persist_tariffs`. Config entry data and the [plan Store](../architecture/state-and-persistence.md) can survive separately. Compare the configured entity and formula pairs with `auto_plan_tariffs`. A partial Auto replan records covered directions and leaves the pending flag for missing data. Clearing it too early loses the retry. Replaying a completed edit can erase newer slot edits. Verified writes run separately so storage latency cannot stall the RAM watchdog.

## Verification

- [Formula tests](../../tests/test_price_formula.py) exercise `test_runtime_arithmetic_and_missing_readings`. [Period tests](../../tests/test_price_intervals.py) include `test_missing_ends_quarter_cadence_never_fill_missing_records`.
- [Tariff tests](../../tests/test_tariffs.py) include `test_tariff_waits_for_separate_export_forecast`, `test_restore_mismatched_tariff_and_auto_plan` and `test_watchdog_corrects_ram_during_stalled_tariff_saves`.
