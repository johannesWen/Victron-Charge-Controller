# Troubleshooting

## Controller switched to Off or stopped updating

Safety watchdog grace period gives sensors time to become available after startup or reload.
It defaults to 90 seconds, accepts 0–600 seconds, and ends early when the required readings are ready.
Set it to `0` to disable this delay.

After this period, missing or unavailable battery SOC or setpoint entities trigger a safety stop and notification.
Unknown SOC or permanent setpoint values also trigger a stop.
An inactive RAM value can be `unknown` and still accept writes.
The notification identifies the failed entities and explains how to resume control.

Open the **Victron Charge Control — Safety Stop** notification and check the listed entities in **Developer Tools → States**. Restore the Victron connection and check the [required readings](getting-started/verify.md) before selecting your desired mode again.

On a connection loss, the controller attempts to send Idle Setpoint to RAM and stops refreshing the active target. Check the [permanent and temporary targets](reference/grid-setpoints.md#permanent-and-temporary-targets) to understand the fallback. If Disable Discharge was holding `0 W`, see [Disable Discharge](operating-guides/disable-discharge.md) for cleanup when communication resumes.

## Unexpected power readings

1. Compare **Desired Action** and **Target Setpoint** with the **Overview** calculation. Target Setpoint is net grid power in W. Battery power and grid power have different [sign conventions](reference/grid-setpoints.md#sign-convention).
2. Check SOC if the action is Idle. For scheduled Charge or Discharge in Auto or Manual, also check the corresponding permission switch. [Battery and Solar Control](operating-guides/battery-and-solar-control.md) explains hysteresis and solar-only export at Min SOC. Allow the confirmation delay after SOC recovery described under [Grid setpoints](reference/grid-setpoints.md#permanent-and-temporary-targets).
3. If the **Limits** term changes the target, check Min Grid Setpoint, Max Grid Setpoint, and reduced feed-in status. Compare the effective export price with the feed-in threshold.
4. If **Battery Power Control** is enabled, inspect the switch’s `feedback_source`, `feedback_status`, `power_w` (battery) and `grid_power_w`. For paired feedback, check that the latest grid and battery report timestamps are at most 12 seconds apart. See [Battery Power Control](operating-guides/battery-power-control.md) for units, signs and fallback behavior.
5. If **Grid Consumer** is enabled, check the load and solar surplus readings. See [Grid Consumer](operating-guides/grid-consumer.md) for the adjustment, delay, and fallback behavior.

## Missing prices or forecast

For gaps in the Plan price chart, check today’s and tomorrow’s published intervals in EPEX Spot. Check both sensor selections and both [price formulas](operating-guides/epex-price-formulas.md) when import and export differ. For a missing PV forecast, check Solar Forecast Status against the [Solcast status table](operating-guides/solcast-forecasts.md).

## Integration does not start after upgrading from before v2.2.1

The controller cannot start until you select the additional AC grid setpoint entity.
Your existing schedules and configuration remain saved.
To update the configuration:

1. Open Settings → Devices & Services → Victron Charge Control.
2. Open the integration entry menu and select Reconfigure.
3. Keep the existing AC power setpoint selection.
4. Select GX Device - AC grid setpoint for AC grid setpoint.
5. Save the configuration. Home Assistant reloads the integration and retries setup.

Finish by [verifying the configured entities](getting-started/verify.md).
