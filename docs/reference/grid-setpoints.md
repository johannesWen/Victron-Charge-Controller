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
