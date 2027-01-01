# Grid setpoints

The grid setpoint is a target for net grid power, expressed in watts (W). A power sensor can report W or kW (`1 kW = 1,000 W`) where the [setup field](../getting-started/setup.md) supports it. Energy meters report cumulative kWh.

## Sign convention

| Setpoint | Meaning |
| --- | --- |
| Positive, for example `3000 W` | Request power from the grid. |
| Negative, for example `-3000 W` | Request power export to the grid. |
| `0 W` | Request zero net grid power. The battery can still supply local loads. |

## Permanent and temporary targets

During active control, the controller first checks that the permanent AC power setpoint matches the bounded Idle Setpoint. It corrects a fresh difference at most once per minute and waits for a matching reading before issuing active RAM targets. Routine refreshes use the temporary AC grid setpoint in RAM every five seconds, including Grid Consumer adjustments during Idle.

Off and safety stops end active refreshes. The controller checks permanent Idle and requests a RAM reset to Idle where cleanup is owed and safe. It also attempts cleanup on orderly shutdown. Conflicts can block these actions. Check [pending cleanup](../troubleshooting.md#controller-switched-to-off-or-stopped-updating) on the original GX.

Mode changes take effect on the first control update that sees them. In Auto and Manual, this also applies to changes to the active schedule slot or its permission switch.
For example, selecting Force Charge requests charging on that update if the battery is eligible and the GX checks pass.
If charging stopped at Max SOC, a sensor-driven restart still requires 30 seconds of confirmation after SOC clears the hysteresis threshold.

Setpoint Deadband ignores small changes during normal power updates.
Editing a power setting or grid limit sends the new effective target once, even when the change is within the deadband.
Safety corrections bypass the deadband. The five-second refresh normally sends the latest target. While waiting for [paired charging feedback](../operating-guides/battery-power-control.md#feedback-status), it can repeat the confirmed positive target for a change within the deadband.
Do not rely on a fixed return time to the permanent target after a connection loss.

## Grid and feed-in limits

Min Grid Setpoint and Max Grid Setpoint bound the normal active target. Their defaults allow up to 5,000 W in either direction. Express feed-in limits as export magnitudes in W. A negative grid setpoint requests export.

In an active mode with Grid Feed-in Control enabled, the controller uses Reduced Max Grid Feed-in if the effective current export price falls below Grid Feed-in Price Threshold. This also limits the requested export during PV Charge and Discharge. A price at or above the threshold selects Default Max Grid Feed-in.

With **Control DC Coupled Feed In** enabled and the GX capability available, the controller also requests DC solar feed-in off in reduced mode and on in normal mode during active control.

**If the export price becomes unavailable** while Grid Feed-in Control is on, **Grid Feed-in Status** shows **Price unavailable**. The controller leaves the numeric feed-in limit and DC PV setting alone. It applies the last confirmed export restriction and any tighter current GX limit. Without a verified GX limit it withholds export requests.

This protection also applies to pending cleanup after Home Assistant restarts. For example, with Idle Setpoint at −500 W and a last confirmed limit of 0 W, the controller verifies permanent Idle at 0 W before resetting RAM to 0 W, even if the GX now reports a limit of 5,000 W. Your Idle Setpoint stays at −500 W. A safety stop stays latched after cleanup.

**Turning Grid Feed-in Control off** stops price-based adjustments. A reduced limit of 0 W can remain on the GX even when **Grid Feed-in Status** shows **default**. In [Overview](../dashboard-card.md#overview), expand **GX status** and read the **Observed** column for **Maximum feed-in**. A value of 0 W means zero export through this setting. The GX value `−1` appears as **Unlimited**. Check measured grid power separately.

See [Defaults](defaults.md) for settings ranges and default values. If Home Assistant loses contact with Victron, see [Controller switched to Off or stopped updating](../troubleshooting.md#controller-switched-to-off-or-stopped-updating).

## Measured grid import limit

Choose a [grid power source](../getting-started/setup.md#2-review-gx-capabilities) during setup or Reconfigure. On the **Settings** card, under **Grid Settings**, set **Max Grid Setpoint** to the site's import ceiling and turn on **Measured Grid Import Limit**. Select the switch label for help. You can also use the switch on the integration's device page. The switch defaults off and restores after restart. It works with a grid meter alone. Use a meter that totals all controlled phases and reports signed W or kW, positive for import and negative for export.

During scheduled charging, SOC recovery and Force Charge, the controller requests the estimated net site load plus **Charge Power**, within the grid setpoint bounds. The meter includes household demand, Grid Consumer loads, PV and battery power. The controller can estimate site load from a reading at a neutral target or from a reading that differs from a known nonzero idle target. After replacing an active or uncertain target with idle, it looks for a report that reaches or crosses the idle target, or for repeated readings away from that target after the five-second settling interval. These estimates assume the battery contribution is small when the meter remains away from the idle target. Victron can still be supplying household loads at idle, in which case the estimate can be low.

The estimator uses the net target sent to RAM, including grid limits and the Idle Setpoint during a pause. The controller attributes measured movement toward that target to the inverter and uses the remaining change to update its load estimate. A small change suppressed by the deadband leaves the previous target in effect. For example, with zero initial demand and a 3 kW request, readings of 0.5, 1.5 and 3 kW keep the target at 3 kW. A simultaneous rise in household demand could produce the same readings. A grid meter alone cannot distinguish the two contributions.

For example, 4 kW of household demand leaves 1 kW for charging under a 5 kW ceiling. Once that charge is established, 2 kW of new PV generation makes room for 3 kW of charging. The grid setpoint stays at 5 kW. A subsequent 1 kW rise in demand reduces the allowance to 2 kW. When estimated site demand consumes the entire ceiling, the controller returns to the configured Idle Setpoint within the active bounds and leaves peak shaving to Victron. Actual site import can exceed the ceiling due to household loads or while the inverter responds.

When charging starts with unknown site load, the limiter can continue an existing positive charging target within the configured limits, including after a restart. Without an existing charge request it falls back to the configured Charge Power. If the meter reports import above the ceiling while site load is unknown, the controller pauses the charge immediately. At a 5 kW ceiling, a 5 kW reading can be 2 kW of site load plus 3 kW of charging, or 5 kW of site load with an idle battery. Repeated 5 kW readings cannot resolve this.

A quick off/on keeps a recent load estimate when the meter, actuator and net command stay the same. A conflicting RAM readback, a changed write with a lost acknowledgement, or a meter movement that could belong to an earlier command can make the contribution unknown again. Select **Grid Setpoint** in [Overview](../dashboard-card.md#overview) to see the **Meter fallback** adjustment to Charge Power when site load is uncertain or the meter is unavailable.

Lowering a 3 kW request to 2 kW while import is rising can produce readings of 2, 2.5 and 3 kW as the inverter finishes its earlier response. The first 2 kW reading alone cannot confirm the revised command took effect. During an ambiguous ramp the limiter retains both a site-load change with steady battery power and an inverter response with steady site load. The newer reading can fit either explanation. If it departs from the latest target's expected path, the controller checks the previous load adjustment against the steady-battery explanation. For a meter-only estimate, the controller moves toward the configured charge request within the estimated site and grid bounds if the adjustment could cause discharge or charging above **Charge Power**.

For example, suppose 4 kW of PV is available and the battery is ramping from 1.5 kW toward 3 kW when Charge Power drops to 2 kW. The revised grid target is −2 kW. If the meter suddenly reports 1.5 kW of import, the estimated site load excluding the battery is now between −1.5 kW and zero. With 2 kW of requested charge, the lowest plausible grid target is +0.5 kW, so the limiter leaves export. An 8.5 kW reading instead implies at least 5.5 kW of site demand. A 5 kW ceiling then leaves zero allowance for charging.

While paused, a single falling reading can reflect the inverter moving toward the Idle Setpoint even if the 7 kW load remains. Charging can resume when the meter establishes headroom, including when repeated below-ceiling readings settle away from the idle target, or when a settled battery and grid pair resolves the ambiguity. If Victron holds net power at its idle target as household demand changes, a grid meter alone may not reveal the change.

The switch exposes the current meter reading in `grid_power_w` and the estimated **requested allowance** in `estimated_charge_w`. The GX battery power reading measures actual charging.

With **Battery Power Control** enabled, a fresh, settled pair of grid and battery reports establishes the net site load during any grid charge. A new meter total updates the allowance even if the matching battery report has yet to arrive. During an ambiguous ramp the controller can retain a positive load adjustment for up to 12 seconds from the older reading in the last settled pair. It limits this adjustment to the previously requested compensation and measured load, then applies the current site-load bounds. Missing power, a failed RAM write or reaching the import ceiling ends this temporary compensation.

During an ambiguous ramp, `estimated_site_load_range_w` gives the lower and upper estimates of site load excluding the battery. When even the lowest plausible site load exhausts the ceiling, the reported allowance is zero. When different allowances fit the readings, `estimated_charge_w` is empty.

| `limit_status` | Meaning |
| --- | --- |
| `disabled` / `inactive` | The switch is off, or there is no eligible grid charge. |
| `active` / `limited` | The estimate allows full or partial Charge Power. Actual battery power can differ, including during a ramp. |
| `battery_contribution_unknown` | The meter cannot identify a single charging allowance. The controller applies any available site-load bounds and leaves `estimated_charge_w` empty. |
| `import_limit_reached` | Estimated site demand consumes the allowance, or the meter shows import above the ceiling with no reliable site load estimate. A returning reading at the ceiling keeps an existing pause in this case. Desired Action shows Idle and the controller requests the configured Idle Setpoint within the active limits. |
| `grid_meter_unavailable` | The reading is missing, invalid or more than 120 seconds old. Desired Action shows Idle and the controller requests the configured Idle Setpoint within the active limits. Charging resumes when a usable reading returns. |
