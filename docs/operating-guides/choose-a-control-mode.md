# Choose a control mode

Use the **Control Mode** selector in the [Overview card](../dashboard-card.md#overview) or the Home Assistant entity. It determines where the controller gets its charge and discharge requests. [SOC protection](battery-and-solar-control.md) and the [grid setpoint limits](../reference/grid-setpoints.md) still govern active requests.

| Goal | Control mode | Behavior |
| --- | --- | --- |
| Schedule from electricity prices | **Auto** | Schedule charging from the import forecast and discharging from the export forecast. Auto uses absolute price thresholds by default. Turn on [Relative Auto Mode](relative-auto-mode.md) to use deltas from the price extrema. |
| Pick when to charge, discharge, or use solar | **Manual** | Follow the slots set in the [Plan card](../dashboard-card.md#plan). Use [fixed plans](fixed-plans.md) for a repeating daily schedule in Manual or to override hours in Auto. |
| Request grid charging now | **Force Charge** | Request charging even with Charge Allowed off. Max SOC and SOC Hysteresis still apply. |
| Request discharging now | **Force Discharge** | Request discharging even with Discharge Allowed off. Min SOC and SOC Hysteresis still apply. |
| Pause charge and discharge requests | **Off** | Stop active refreshes and request cleanup of owned overrides. Readings, energy tracking and schedules remain available. |

Selecting Auto from another mode recalculates the schedule from available prices. Restarting Home Assistant in Auto and the [one-time upgrade resume](../getting-started/migration.md#check-what-was-restored) preserve the saved plan. A pending [tariff change](epex-price-formulas.md) can trigger a new calculation.

Charge Allowed and Discharge Allowed govern scheduled Charge and Discharge in Auto and Manual. You can change either switch from the dashboard or an automation at any time. Switching modes preserves both values, and Auto or Manual uses the latest values when you return.

For example, turn off Charge Allowed during Force Charge. Charging continues while SOC allows it. Switch back to Auto or Manual with Charge Allowed off and the controller skips scheduled Charge periods. The same applies to Discharge Allowed during Force Discharge and to scheduled Discharge when you return.

## SOC Recovery

With [SOC Recovery enabled](../getting-started/setup.md#2-review-gx-capabilities) and **Charge Allowed** on, Auto and Manual can request grid charging **outside a Charge slot**. Recovery takes priority over a scheduled Discharge or PV Charge. The plan itself stays unchanged.

Suppose the configured GX minimum is **20%** and the offsets have their default values. Recovery starts at **18% or below** (two percentage points below the minimum). It continues through 20% and targets **21%** (one point above), capped by **Max SOC**. Once recovery completes, the controller checks the slot active at that time. SOC protection and grid limits still apply.

After a Max SOC stop, an existing recovery request normally needs 30 seconds of continuous eligibility to restart. If the GX minimum goes more than 120 seconds without a valid update, recovery waits for a fresh reading and starts that interval again. A regular Charge slot can still qualify independently.

Use the **configured GX minimum** for this comparison. The controller’s Min SOC governs discharge, and the BatteryLife active limit is a separate reading. If charging pauses, check the target and messages in [Overview](../dashboard-card.md#overview).

## Blocked hours

The recurring lists in **Settings → Blocked Hours** filter automatic price selection by direction. Blocking charging at 18 stops Auto from choosing a Charge period that overlaps 18:00–19:00 Home Assistant local time. Recalculate in Auto to update an existing schedule.

An explicit Charge slot for today, a fixed plan or Force Charge can still use that hour. The same rule applies to Discharge and Force Discharge. Blocking automatic charging also leaves PV Charge and SOC Recovery available.

## When the schedule changes

The **Auto** tab in Plan shows the effective schedule for both Auto and Manual. A dated edit changes the selected intervals immediately. Editing an active [fixed plan](fixed-plans.md) leaves its applied hours in place until reapplication.

**Replan Hours** appear as **Recalculation Hours** in Settings. The initial refresh is at 18:00 Home Assistant local time. An empty list disables timed refreshes. At each refresh, Auto uses available prices. Manual clears regular Charge and Discharge, keeps unexpired manual PV Charge and reapplies the active fixed plan. See [the worked example](fixed-plans.md#apply-a-plan-and-change-it).

## Combine a mode with power controls

| Goal | Control | When it applies |
| --- | --- | --- |
| Control charging and discharging power at the battery | [Battery Power Control](battery-power-control.md) | Regular Charge, SOC Recovery and full Discharge in Auto or Manual, plus both Force modes. Requires GX battery power. |
| Account for a large load, such as an EV charger | [Grid Consumer](grid-consumer.md) | Auto, Manual, and both Force modes, including Idle and PV Charge. During Charge and full Discharge, active battery feedback takes over the adjustment. |
| Protect SOC and use surplus solar | [Battery and Solar Control](battery-and-solar-control.md) | SOC limits apply to charging and discharging. A solar surplus sensor supports PV Charge slots in Auto or Manual, and solar-only export near the discharge limit. |
| Prevent the battery from discharging during a charging window | [Disable Discharge](disable-discharge.md) | Regular Charge slots in Auto or Manual and throughout Force Charge, even when Max SOC pauses charging. Requires the GX RAM discharge override. |

Use [Solcast forecasts](solcast-forecasts.md) to view expected PV generation, and [Cost and energy tracking](cost-and-energy-tracking.md) to review the resulting grid import, export, cost, and revenue.
