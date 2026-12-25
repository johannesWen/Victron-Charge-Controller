# Cost and energy tracking

For cost tracking, select a GX grid meter or independent HA counters for cumulative import and export in kWh. Each HA counter overrides its direction on the GX meter. A [changed source](../getting-started/migration.md#check-what-was-restored) starts a fresh baseline without changing historical totals.
History uses the same import and export tariffs as battery control. A tariff change applies from the next meter reading. Earlier History totals retain the rate used when recorded. During a price outage, the energy meters continue tracking kWh, and History can still value each direction that has a constant tariff.

History tracks cost and revenue separately.

- Positive prices add grid consumption to cost and grid feed-in to revenue.
- Negative prices add grid consumption to revenue and grid feed-in to cost.
- History uses the supplied price as entered and adds no separate fees or taxes.

Set tariffs with [EPEX price formulas](epex-price-formulas.md) and see [Costs and energy](../dashboard-card.md#costs-and-energy) to explore the totals in the History view.
