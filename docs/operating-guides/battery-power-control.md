# Battery Power Control

Check that the GX reports **Battery power** in W, positive for charging and negative for discharging.
Enable **Battery Power Control** in Overview → Settings or beside the power sliders in Settings → Charge / Discharge.
It defaults off and restores its on/off state after restart. No extra tuning parameters are needed.
The switch exposes signed battery and grid watts in `power_w` and `grid_power_w`.
Check `source_configured`, `source_available`, `grid_source_type` and `grid_source_available` to distinguish a missing capability from a temporary outage. Only an external grid meter has a `grid_source_entity`. Native measurements work even with their HA sensors disabled or renamed.

During regular Charge and full Discharge, including Force Charge and Force Discharge,
Charge Power and Discharge Power become desired battery watts while feedback is active.
Feedback does not apply to PV Charge, solar-only discharge at Min SOC, Idle, or Off.

## Paired grid and battery feedback

Choose a GX or external [grid power source](../getting-started/setup.md#2-review-gx-capabilities) that measures
net active power at the grid connection across the same phases as the controlled grid setpoint.
The meter must report W or kW, with **positive power for grid import and negative power for export**.
A household load meter, an energy counter and the requested grid setpoint measure different quantities.

Force Charge and full Force Discharge use the following calculation. With **Measured Grid Import Limit** enabled, scheduled charging and SOC recovery use it too, up to **Max Grid Setpoint**.

`grid target = measured grid watts + desired signed battery watts − measured battery watts`

For example, the battery is accepting 100 W with a 2,000 W charge target and the site is importing 600 W.
The controller requests 2,500 W on each fresh pair of readings. If site import rises to 1,600 W while
battery power stays at 100 W, it requests 3,500 W. A battery with limited charge acceptance may
continue to miss the target. For discharge, a −2,000 W target, 400 W of grid import and −100 W
of battery power give a −1,500 W grid request.

## Battery-only feedback

With **Measured Grid Import Limit** off, scheduled charging and SOC recovery use battery-only feedback. Scheduled full Discharge also uses battery-only feedback. Choosing **No GX grid power** under **Reconfigure** restores battery-only feedback for the Force modes.

`grid target = applied grid watts + desired signed battery watts − measured battery watts`

For example, `3000 W` applied grid, `2000 W` measured battery charging and `3000 W` desired
battery charging request `4000 W` grid. A discharge target uses negative desired battery watts.
Both methods account for loads and generation. While feedback is active the separate solar-surplus
and Grid Consumer offsets are zero. In [Overview](../dashboard-card.md#overview), select **Grid Setpoint**.
**Setting** shows the desired signed battery power. **Battery feedback** shows grid watts minus
measured battery watts when the result is nonzero. If a limit applies, the original target appears in parentheses.

## Feedback status

The switch’s `feedback_source` identifies the selected method (`grid_and_battery` or `battery_only`)
for an eligible action. The `feedback_status` attribute reads `disabled` when the switch is off,
`inactive` for an ineligible action, `waiting` while establishing settled feedback,
`active` while applying a correction and `fallback` when readings cannot be used.

At startup the controller uses the normal grid target until feedback is ready. Each report must
be at most 120 seconds old and follow the five-second settling interval after a changed actuator
write. Repeating a RAM command at the same setpoint leaves the settling interval unchanged.
Repeated reports of the same value count as fresh readings.

In paired mode the grid and battery report timestamps must be at most 12 seconds apart.
Either meter can report first. With a native three-phase grid source, the controller waits up to 100 ms for the other phases before using a new sum for feedback. A battery reading arriving between phases can then be paired with the completed sum. A missing phase pauses measured charging immediately. A partial sum at or above the import ceiling triggers an immediate check for exhausted headroom. It cannot by itself raise the charging target or release a pause.

During measured charging, the controller can retain recent household demand while the inverter responds. For up to 12 seconds from the older reading in a settled pair, a small change within Setpoint Deadband can leave the positive RAM command unchanged even at its five-second refresh. If a small adjustment has already reached the GX before a pair is ready, the controller can also repeat that target when both sensors have updated since the adjustment and both readings are at most five seconds old at the control decision. This gives both sensors time to report after settling. The calculated Target Setpoint can differ from the refreshed command during that interval.

With **Measured Grid Import Limit** enabled during charging, each accepted grid total updates the allowance. If the battery report is delayed, invalid or stale, the grid meter continues to limit charging until a fresh, settled pair arrives. Loss of the grid reading pauses grid charging. See [Measured grid import limit](../reference/grid-setpoints.md#measured-grid-import-limit).

With measured limiting off, paired feedback holds its last fresh correction while waiting for the second meter within the pairing window. Stale, invalid or mismatched readings restore the normal grid target, including solar and Grid Consumer adjustments.
The switch tooltip shows the current status. You can turn the switch off during a sensor outage.

Check that the source reports current power promptly. Repeatedly publishing old measurements can hide a fault.
Delayed measurements can make the grid target oscillate despite the five-second settling period.

SOC protection, grid setpoint bounds, reduced feed-in limits and device limits still apply.
Actual battery power is not guaranteed to reach the requested target.

Compare the battery sign convention above with the [grid setpoint convention](../reference/grid-setpoints.md). See [Unexpected power readings](../troubleshooting.md#unexpected-power-readings) for checks to make when feedback falls back or the target differs from measured power.
