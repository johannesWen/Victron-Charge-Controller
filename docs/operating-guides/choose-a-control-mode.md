# Choose a control mode

Use the **Control Mode** selector in the [Overview card](../dashboard-card.md#overview) or the Home Assistant entity. It determines where the controller gets its charge and discharge requests. [SOC protection](battery-and-solar-control.md) and the [grid setpoint limits](../reference/grid-setpoints.md) still govern active requests.

| Goal | Control mode | Behavior |
| --- | --- | --- |
| Schedule from electricity prices | **Auto** | Schedule charging from the import forecast and discharging from the export forecast. Auto uses absolute price thresholds by default. Turn on [Relative Auto Mode](relative-auto-mode.md) to use deltas from the price extrema. |
| Pick when to charge, discharge, or use solar | **Manual** | Follow the slots set in the [Plan card](../dashboard-card.md#plan). Use [fixed plans](fixed-plans.md) for a repeating daily schedule in Manual or to override hours in Auto. |
| Request grid charging now | **Force Charge** | Request charging without waiting for a schedule slot, subject to Charge Allowed and Max SOC. |
| Request discharging now | **Force Discharge** | Request discharging without waiting for a schedule slot, subject to Discharge Allowed and the discharge SOC limits. |
| Pause charge and discharge requests | **Off** | Apply Idle Setpoint and stop active grid target refreshes. |

Selecting Auto from another mode recalculates the schedule. Restarting Home Assistant in Auto restores the saved schedule. Use [EPEX price formulas](epex-price-formulas.md) to include taxes, fixed rates, or other components of your tariff in the schedule and costs.

## Combine a mode with power controls

| Goal | Control | When it applies |
| --- | --- | --- |
| Control charging and discharging power at the battery | [Battery Power Control](battery-power-control.md) | Regular Charge and full Discharge in Auto or Manual, plus both Force modes. Requires a battery power sensor. |
| Account for a large load, such as an EV charger | [Grid Consumer](grid-consumer.md) | Auto, Manual, and both Force modes, including Idle and PV Charge. During Charge and full Discharge, active battery feedback takes over the adjustment. |
| Protect SOC and use surplus solar | [Battery and Solar Control](battery-and-solar-control.md) | SOC limits apply to charging and discharging. A solar surplus sensor supports PV Charge slots in Auto or Manual, and solar-only export near the discharge limit. |
| Prevent the battery from discharging during a charging window | [Disable Discharge](disable-discharge.md) | Regular Charge slots in Auto or Manual and throughout Force Charge, even if charging is paused by Max SOC or Charge Allowed. Requires a writable Maximum discharge power entity. |

Use [Solcast forecasts](solcast-forecasts.md) to view expected PV generation, and [Cost and energy tracking](cost-and-energy-tracking.md) to review the resulting grid import, export, cost, and revenue.
