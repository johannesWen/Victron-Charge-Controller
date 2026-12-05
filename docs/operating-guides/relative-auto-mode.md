# Relative Auto Mode

Settings → Auto Mode contains **Relative Auto Mode**, available in every control mode.
It defaults off, preserving absolute price thresholds and duration budgets.
When enabled, the existing price threshold numbers become **Charge Price Delta** and **Discharge Price Delta**, in ct/kWh, with the same entity IDs, values, ranges and steps.
Deltas are signed and may be negative:

- Charge when `price <= price_reference_max - Charge Price Delta`.
- Discharge when `price >= price_reference_min + Discharge Price Delta`.
- Charging wins if both comparisons qualify.

The charge reference is the maximum import price. The discharge reference is the minimum export price. Both span current and future price intervals, including tomorrow or later, before blocked-hour and PV Charge exclusions.
A negative charge delta places its cutoff above the maximum; a negative discharge delta places its cutoff below the minimum.
Charge Duration and Discharge Duration limit Relative Auto Mode as well as Absolute Auto Mode. Auto independently chooses the cheapest qualifying charge periods and the most expensive qualifying discharge periods, up to each duration across available current and future prices. It takes whole price periods without exceeding either budget; 0 h selects none for that action. For example, a 1 h charge budget can select four qualifying 15-minute periods even when 3 hours qualify. If the selected periods overlap, charging wins and discharge time is not refilled.
Permission switches, SOC protection, recurring blocks, PV Charge exclusions and fixed-plan overrides still apply.

In both price modes, automatic selection takes whole eligible price intervals without exceeding each duration budget. For example, 1.25 hours can select five quarters from a 15-minute feed; an hourly feed selects one whole hour. The budgets span the available current and future data, rather than guaranteeing a duration each day. Existing entity IDs and saved duration values remain valid.

In the Price chart, both days show the same calculated absolute cutoffs using `sensor.<entity_prefix>_charge_plan` attributes `price_reference_min` and `price_reference_max`, in ct/kWh.
Prices from Today and Tomorrow set the padded scale for each plot. In the two-plot view, the charging cutoff uses the import scale and the discharging cutoff uses the export scale. In the combined view, both cutoffs use the same price scale. Cutoff lines appear within the scale, including at its limits. A missing reference hides the corresponding relative cutoff.
Hold and drag a cutoff line to edit its delta; the delta is limited to the existing number entity's range and step before the displayed cutoff is calculated.
Changing relative mode, its reference prices, the plot’s price scale, or the threshold being dragged cancels an active drag without saving it.

Reference prices and chart lines can refresh without recalculating the saved schedule: the lines show the current selection cutoffs.
Recalculate, existing Auto-setting changes and configured Recalculation Hours update the schedule; this adds no new recalculation cadence.
Changing Relative Auto Mode recalculates only while the control mode is Auto.
The switch (`switch.<entity_prefix>_relative_auto_mode`), saved duration values and existing schedules survive restart; restoring the switch does not replan.
Cards connected to older installations without this switch show absolute settings and a disabled toggle.

See [EPEX price formulas](epex-price-formulas.md) to set the import and export tariffs Auto uses.
