# Entities

## Read-only observations

These sensors report the current GX session and selected grid source. Renaming or disabling an HA mirror leaves native control inputs intact.

| Entity | Meaning |
| --- | --- |
| GX connection | Binary sensor for both required MQTT channels. Check control blockers separately. |
| Last GX communication | Timestamp of the latest successful report. |
| Battery SOC, Battery power, Grid power | Battery percentage and signed power readings in W. Positive means charging for battery and import for grid. |
| Configured minimum SOC, Active SOC limit | Optional recovery reference and BatteryLife diagnostic respectively. |
| Observed permanent setpoint, Observed RAM setpoint | Latest grid settings. `observation_state` distinguishes an inactive override from a valid number. |
| Observed maximum feed-in, Observed discharge hold | Additional diagnostics, disabled by default. |

## Recording diagnostics

These eight entities start disabled on installation and upgrade. Open **Settings → Devices & services → Victron Charge Control**, select the controller device, show disabled entities and enable the ones you need. Enabling them preserves your [recording settings](actions.md#diagnostic-recording) and sends no extra requests to the GX.

| Entity | Meaning |
| --- | --- |
| Recording Active | On while a recording is open, including finalization. |
| Ring Buffer Active | Shows `ring_active` from `recording_status`. Check `ring_coverage_seconds` for actual coverage in memory. |
| Recording Error | On when `recording_status` reports a recorder error. A GX safety stop alone leaves it off. |
| Recording Remaining | Seconds left until the deadline, zero when idle or finalizing. |
| Recordings Count | Number of saved recordings, including partial and protected sessions. |
| Recording Storage Used | Size of the private database in decimal MB, including settings, indexes and in-progress writes. It can stay above zero after deleting all recordings. |
| Last Recording | UTC start time of the most recently saved recording (`last_recording`), `unknown` when none are stored. |
| Dropped Samples | Known missing samples in the active recording, otherwise the most recently saved one. Zero when no recording exists. |

If Home Assistant cannot load the catalog, `recorder_available` is false in `recording_status`. Recording Error turns on and the other seven entities are `unavailable`. Restore storage access and run `victron_charge_control.recording_status` to retry. The entities expose no comments, recording IDs, links or file paths. Changes in recording state and sample loss are reported promptly. During recording, routine progress updates arrive roughly every 30 seconds. Use `recording_status` for an up-to-date countdown.

### Recording storage alert

Enable **Recording Error** and **Recording Storage Used**. Paste this example into a new automation's YAML editor and adjust the entity IDs if you renamed them. It posts a Home Assistant notification when the recorder reports a problem or usage crosses 400 MB, 80% of the default limit. Adjust the threshold if you change the limit.

```yaml
alias: Check Victron recording storage
triggers:
  - trigger: state
    entity_id: binary_sensor.victron_charge_control_recording_error
    to: "on"
  - trigger: numeric_state
    entity_id: sensor.victron_charge_control_recording_storage_used
    above: 400
actions:
  - action: persistent_notification.create
    data:
      notification_id: victron_recording_alert
      title: Check Victron recordings
      message: Open Diagnostics to check recorder errors and available storage.
```

## Controller entities

| Entity | Platform | Description |
| --- | --- | --- |
| Control Mode | Select | `off`, `auto`, `manual`, `force_charge`, or `force_discharge`. |
| Charge Allowed | Switch | Allows scheduled grid charging and [SOC Recovery](../operating-guides/choose-a-control-mode.md#soc-recovery) in Auto and Manual. Force Charge and PV Charge work independently of this switch. |
| Discharge Allowed | Switch | Allow scheduled discharge in Auto and Manual, including solar-only export during a Discharge slot. Force Discharge works independently of this switch. |
| Disable Discharge | Switch | Prevent battery discharge during Charge slots and Force Charge. See [Disable Discharge](../operating-guides/disable-discharge.md). |
| Battery Power Control | Switch | Target measured battery watts during Charge and full Discharge; defaults off and restores after restart. See [Battery Power Control](../operating-guides/battery-power-control.md). |
| Measured Grid Import Limit | Switch | Use the site meter to limit scheduled grid charging, SOC Recovery and Force Charge. Defaults off and restores after restart. See [Measured grid import limit](grid-setpoints.md#measured-grid-import-limit). |
| Relative Auto Mode | Switch | Use signed price deltas with Charge and Discharge Duration budgets; defaults off and restores without replanning. See [Relative Auto Mode](../operating-guides/relative-auto-mode.md). |
| Grid Consumer | Switch | Enable the load adjustment described in [Grid Consumer](../operating-guides/grid-consumer.md). |
| Grid Feed-in Control | Switch | Enables price-based limits. Turning it off can leave the reduced limit on the GX. [Check the observed setting](grid-setpoints.md#grid-and-feed-in-limits). |
| Control DC Coupled Feed In | Switch | Also control the optional DC PV feed-in setting during price-based limiting. |
| Min SOC | Number | Minimum battery charge level. |
| Max SOC | Number | Maximum battery charge level. |
| SOC Hysteresis | Number | Buffer before charging or discharging resumes at a battery limit. |
| Charge Power | Number | Target grid import while charging, or desired battery charging watts with active Battery Power Control. |
| Discharge Power | Number | Discharge power component, or desired battery discharge watts with active Battery Power Control. |
| PV Charging Battery Share | Number | Percentage of spare solar power sent to the battery. |
| Idle Setpoint | Number | Base grid target for an Idle action. Grid Consumer can adjust the target in active control modes. |
| Min Grid Setpoint | Number | Lowest allowed grid setpoint. |
| Max Grid Setpoint | Number | Highest allowed grid setpoint. |
| Setpoint Deadband | Number | Minimum change in watts for normal power updates. Set to `0` to disable. |
| Cheapest Hours (Charge Duration in the card) | Number | Auto charge duration budget in hours in both price modes, adjustable from 0 to 12 in 0.25-hour steps. |
| Expensive Hours (Discharge Duration in the card) | Number | Auto discharge duration budget in hours in both price modes, adjustable from 0 to 12 in 0.25-hour steps. |
| Charge Price Threshold | Number | Absolute maximum charging price, or signed Charge Price Delta below the reference maximum in Relative Auto Mode (ct/kWh). |
| Discharge Price Threshold | Number | Absolute minimum discharging price, or signed Discharge Price Delta above the reference minimum in Relative Auto Mode (ct/kWh). |
| Grid Feed-in Price Threshold | Number | Reduce feed-in when the price falls below this value. |
| Default Max Grid Feed-in | Number | Normal feed-in limit. |
| Reduced Max Grid Feed-in | Number | Export limit when prices are low. Also limits PV Charge and Discharge targets. |
| Blocked Charging Hours | Text | Comma-separated local hours excluded from Auto’s price-based Charge selection. |
| Blocked Discharging Hours | Text | Comma-separated local hours excluded from Auto’s price-based Discharge selection. |
| Replan Hours | Text | **Recalculation Hours** in Settings. Comma-separated Home Assistant local hours, initially `18` for 18:00. An empty list disables timed refreshes. |
| Import price formula (Buy Price) | Text | Tariff for buying electricity in ct/kWh, such as `25` or `price + 5`. |
| Export price formula (Sell Price) | Text | Tariff for selling electricity in ct/kWh, such as `8` or `price - 2`. |
| Active Fixed Plan | Select | Applies a numbered template to today and tomorrow. Select `off` to remove it. Auto can then recalculate from available prices. |
| Recalculate Schedule | Button | Rebuilds regular Charge and Discharge in Auto with available prices, then reapplies any active fixed plan. |
| Desired Action | Sensor | Current computed action: charge, pv_charge, discharge, or idle. |
| Target Setpoint | Sensor | Current computed grid setpoint in watts. |
| Current Price | Sensor | Primary EPEX sensor reading with effective `import_price_eur_per_kwh` and `export_price_eur_per_kwh` attributes. |
| Charge Hours | Sensor | Scheduled charging slots, with dates. |
| Discharge Hours | Sensor | Scheduled discharging slots, with dates. |
| PV Charge Hours | Sensor | Scheduled solar charging slots, with dates. |
| Blocked Charging Hours | Sensor | Active charging block list. |
| Blocked Discharging Hours | Sensor | Active discharging block list. |
| Charge Plan | Sensor | Plan for today and tomorrow; nullable `price_reference_min` and `price_reference_max` attributes hold current/future price extrema in ct/kWh before block/PV exclusions. |
| Fixed Plans | Sensor | Number of saved plans. Attributes contain the plans and active plan number. |
| Last Schedule Update | Sensor | Timestamp of the last schedule calculation. |
| Grid Feed-in Status | Sensor | Price policy state, `default`, `reduced` or `Price unavailable`. The GX can still report 0 W when this shows `default`. |
| Grid Energy Cost | Sensor | Cumulative grid energy cost in EUR at the applicable buy or sell price. |
| Grid Energy Revenue | Sensor | Cumulative grid energy revenue in EUR at the applicable buy or sell price. |
| Grid Energy Import | Sensor | Total tracked grid import in kWh. |
| Grid Energy Export | Sensor | Total tracked grid export in kWh. |
| Solar Surplus Mean (15 min) | Sensor | Average spare solar power over 15 minutes, in watts. Requires a solar surplus sensor. |
| Solar Surplus Mode | Sensor | Battery protection stage: `normal`, `solar_only`, or `blocked`. Desired Action shows whether the controller requests discharge. |

### Compare the schedule and Desired Action

With SOC Recovery enabled and Charge Allowed on, Auto and Manual can request grid charging outside a Charge slot, even during Discharge. With a configured GX minimum of 20% and default offsets, recovery starts at 18% or below and targets 21%, capped at Max SOC. Check `soc_recovery_target` and `soc_recovery_pause_reason` on **Desired Action**.

The **Fixed Plans** sensor shows the saved templates. Editing an active template leaves applied hours in **Charge Plan** until reapplication. A dated edit takes effect immediately. At [Replan Hours](../operating-guides/fixed-plans.md#replan-hours), Manual clears regular Charge and Discharge, keeps unexpired manual PV Charge and reapplies the active plan. [Recurring blocks](../operating-guides/choose-a-control-mode.md#blocked-hours) still allow explicit slots, fixed plans and Force modes.

The Charge Plan's detailed `plan`, `charge_hours`, `discharge_hours`, and `pv_charge_hours` attributes and the schedule sensors' `slots` attributes remain available live to cards and automations. Future recorder history omits these arrays to stay within Home Assistant's attribute size limit. Existing history is preserved and saved schedules still restore after restart.

See also [Actions](actions.md), [Defaults](defaults.md), and [Grid setpoints](grid-setpoints.md).
