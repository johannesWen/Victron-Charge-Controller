# Choose a control mode

Use the **Control Mode** selector in the [Overview card](../dashboard-card.md#overview) or the Home Assistant entity. It determines where the controller gets its charge and discharge requests. [SOC protection](battery-and-solar-control.md) and the [grid setpoint limits](../reference/grid-setpoints.md) still govern active requests.

| Goal | Control mode | Behavior |
| --- | --- | --- |
| Schedule from electricity prices | **Auto** | Schedule charging from the import forecast and discharging from the export forecast. Auto uses absolute price thresholds by default. Turn on [Relative Auto Mode](relative-auto-mode.md) to use deltas from the price extrema. |
| Pick when to charge, discharge, or use solar | **Manual** | Follow the slots set in the [Plan card](../dashboard-card.md#plan). Use [fixed plans](fixed-plans.md) for a repeating daily schedule in Manual or to override hours in Auto. |
| Request grid charging now | **Force Charge** | Request charging even with Charge Allowed off. Max SOC and SOC Hysteresis still apply. |
| Request discharging now | **Force Discharge** | Request discharging even with Discharge Allowed off. Min SOC and SOC Hysteresis still apply. |
| Pause charge and discharge requests | **Off** | Stop active refreshes and request cleanup of owned overrides. Readings, energy tracking and schedules remain available. |

Selecting Auto from another mode recalculates the schedule. The [one-time upgrade resume](../getting-started/migration.md#check-what-was-restored) preserves the saved Auto plan. Restarting Home Assistant in Auto restores the saved schedule. Use [EPEX price formulas](epex-price-formulas.md) to include taxes, fixed rates, or other components of your tariff in the schedule and costs.

Charge Allowed and Discharge Allowed govern scheduled Charge and Discharge in Auto and Manual. You can change either switch from the dashboard or an automation at any time. Switching modes preserves both values, and Auto or Manual uses the latest values when you return.

For example, turn off Charge Allowed during Force Charge. Charging continues while SOC allows it. Switch back to Auto or Manual with Charge Allowed off and the controller skips scheduled Charge periods. The same applies to Discharge Allowed during Force Discharge and to scheduled Discharge when you return.

## Combine a mode with power controls

| Goal | Control | When it applies |
| --- | --- | --- |
| Control charging and discharging power at the battery | [Battery Power Control](battery-power-control.md) | Regular Charge and full Discharge in Auto or Manual, plus both Force modes. Requires GX battery power. |
| Account for a large load, such as an EV charger | [Grid Consumer](grid-consumer.md) | Auto, Manual, and both Force modes, including Idle and PV Charge. During Charge and full Discharge, active battery feedback takes over the adjustment. |
| Protect SOC and use surplus solar | [Battery and Solar Control](battery-and-solar-control.md) | SOC limits apply to charging and discharging. A solar surplus sensor supports PV Charge slots in Auto or Manual, and solar-only export near the discharge limit. |
| Prevent the battery from discharging during a charging window | [Disable Discharge](disable-discharge.md) | Regular Charge slots in Auto or Manual and throughout Force Charge, even when Max SOC pauses charging. Requires the GX RAM discharge override. |

Use [Solcast forecasts](solcast-forecasts.md) to view expected PV generation, and [Cost and energy tracking](cost-and-energy-tracking.md) to review the resulting grid import, export, cost, and revenue.
