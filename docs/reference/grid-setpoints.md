# Grid setpoints

The grid setpoint is a target for net grid power, expressed in watts (W). A power sensor can report W or kW (`1 kW = 1,000 W`) where the [setup field](../getting-started/setup.md) supports it. Energy meters report cumulative kWh.

## Sign convention

| Setpoint | Meaning |
| --- | --- |
| Positive, for example `3000 W` | Request power from the grid. |
| Negative, for example `-3000 W` | Request power export to the grid. |
| `0 W` | Request zero net grid power. The battery can still supply local loads. |

## Permanent and temporary targets

The permanent AC power setpoint stays at Idle Setpoint.
Active targets use the temporary AC grid setpoint in RAM, refreshed every five seconds.
This includes Grid Consumer adjustments during an Idle action.
Off and safety stops send Idle Setpoint to RAM and stop active refreshes.
The controller retries failed idle writes and attempts an idle reset when the integration unloads.

Mode changes take effect on the first control update that sees them. In Auto and Manual, this also applies to changes to the active schedule slot or its permission switch.
For example, selecting Force Charge requests an update and starts charging on that update if the battery is eligible.
If charging stopped at Max SOC, a sensor-driven restart still requires 30 seconds of confirmation after SOC clears the hysteresis threshold.

Setpoint Deadband ignores small changes during normal power updates.
Editing a power setting or grid limit sends the new effective target once, even when the change is within the deadband.
The five-second refresh and safety corrections also bypass this limit.
Do not rely on a fixed return time to the permanent target after a connection loss.

## Grid and feed-in limits

Min Grid Setpoint and Max Grid Setpoint bound the normal active target. Their defaults allow up to 5,000 W in either direction. Express feed-in limits as export magnitudes in W. A negative grid setpoint requests export.

When Grid Feed-in Control is enabled, the controller uses Reduced Max Grid Feed-in if the effective current export price falls below Grid Feed-in Price Threshold. This also limits the requested export during PV Charge and Discharge. A price at or above the threshold selects Default Max Grid Feed-in.

If the effective export price becomes unavailable, reduced mode ends and Grid Feed-in Status reports `default`. The controller skips the numeric limit write, so the existing GX max feed-in limit stays in effect.

If you linked a DC-coupled PV switch and enabled **Control DC Coupled Feed In**, the controller turns that switch off in reduced mode and on in normal mode during active control. When the price becomes unavailable, the switch can therefore turn on while the GX max feed-in limit stays at its previous value.

See [Defaults](defaults.md) for settings ranges and default values. If Home Assistant loses contact with Victron, see [Controller switched to Off or stopped updating](../troubleshooting.md#controller-switched-to-off-or-stopped-updating).

## Measured grid import limit

Select **Grid power sensor** in the integration configuration, set **Max Grid Setpoint** to the site's import ceiling, then turn on **Measured Grid Import Limit** on the integration's device page. The switch defaults off and restores after restart. It works with a grid meter alone. Use a meter that totals all controlled phases and reports signed W or kW, positive for import and negative for export.

During scheduled charging and Force Charge, the controller estimates site demand by subtracting the last successfully allocated charging watts from a new meter reading. It starts with a zero allocation. It requests enough net import to cover the estimated load and up to **Charge Power**, subject to the grid setpoint bounds. The meter already includes Grid Consumer loads and PV.

For example, 4 kW of household demand leaves 1 kW for charging under a 5 kW ceiling. With 2 kW of PV, the same household can charge at 3 kW. The grid setpoint is 5 kW in both cases. If demand rises by 1 kW, the allowance falls to 2 kW. If site demand consumes the entire ceiling, the controller allocates zero charging and keeps the net target at the ceiling. Victron manages peak shaving. Actual site import can exceed the ceiling due to household loads or while the inverter responds.

The switch exposes the current reading in `grid_power_w` and the requested charging allowance in `estimated_charge_w`. A grid meter alone cannot measure actual battery charging. In Force Charge, an enabled Battery Power Control can refine the estimate using a fresh, settled pair of meter and battery reports. A newer grid reading updates the allowance immediately. Scheduled charging uses grid-only limiting while the switch is on.

| `limit_status` | Meaning |
| --- | --- |
| `disabled` / `inactive` | The switch is off, or there is no eligible grid charge. |
| `active` / `limited` | The estimate allows full or partial Charge Power. |
| `import_limit_reached` | Site demand consumes the import allowance. Desired Action shows Idle. |
| `grid_meter_unavailable` | The reading is missing, invalid or more than 120 seconds old. Desired Action shows Idle and the controller requests the configured Idle Setpoint within the active limits. Charging resumes when a usable reading returns. |
