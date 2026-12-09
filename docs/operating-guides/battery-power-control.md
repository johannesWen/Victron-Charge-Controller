# Battery Power Control

Select the optional **Battery power sensor** (`battery_power_entity`) during integration setup,
or in Settings → Devices & Services → Victron Charge Control → Configure or Reconfigure.
The sensor must report W or kW, with **positive power for charging and negative power for discharging**.
Enable **Battery Power Control** in Overview → Settings or beside the power sliders in Settings → Charge / Discharge.
It defaults off and restores its on/off state after restart. No extra tuning parameters are needed.
The switch exposes the battery sensor and its signed watts in `source_entity` and `power_w`,
and the optional grid meter in `grid_source_entity` and `grid_power_w`.
Without a configured sensor the card disables the toggle and explains how to configure it.

During regular Charge and full Discharge, including Force Charge and Force Discharge,
Charge Power and Discharge Power become desired battery watts while feedback is active.
Feedback does not apply to PV Charge, solar-only discharge at Min SOC, Idle, or Off.

## Paired grid and battery feedback

Select **Grid power sensor** during setup, Configure or Reconfigure. Choose a separate meter that measures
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

With **Measured Grid Import Limit** off, scheduled charging and SOC recovery use battery-only feedback. Scheduled full Discharge also uses battery-only feedback. Clearing the grid sensor field in Configure or Reconfigure restores battery-only feedback for the Force modes.

`grid target = applied grid watts + desired signed battery watts − measured battery watts`

For example, `3000 W` applied grid, `2000 W` measured battery charging and `3000 W` desired
battery charging request `4000 W` grid. A discharge target uses negative desired battery watts.
Both methods account for loads and generation. While feedback is active the separate solar-surplus
and Grid Consumer offsets are zero. In Overview, **Setting** shows the desired signed battery power,
**Battery feedback** shows grid watts minus measured battery watts, and **Limits** shows any clamp.

## Feedback status

The switch’s `feedback_source` identifies the selected method (`grid_and_battery` or `battery_only`)
for an eligible action. The `feedback_status` attribute reads `disabled` when the switch is off,
`inactive` for an ineligible action, `waiting` while establishing settled feedback,
`active` while applying a correction and `fallback` when readings cannot be used.

At startup the controller uses the normal grid target until feedback is ready. Each report must
be at most 120 seconds old and follow the five-second settling interval after a changed actuator
write. Repeating a RAM command at the same setpoint leaves the settling interval unchanged.
Home Assistant’s `last_reported` timestamp advances even when a meter reports the same value again.

In paired mode the grid and battery report timestamps must be at most 12 seconds apart.
Either meter can report first. With **Measured Grid Import Limit** enabled during charging, a new grid reading updates the allowance immediately. If the battery report is delayed, invalid or stale, the grid meter continues to limit charging until a fresh, settled pair arrives. Loss of the grid reading pauses grid charging. See [Measured grid import limit](../reference/grid-setpoints.md#measured-grid-import-limit).

With measured limiting off, paired feedback holds its last fresh correction while waiting for the second meter within the pairing window. Stale, invalid or mismatched readings restore the normal grid target, including solar and Grid Consumer adjustments.
The switch tooltip shows the current status. You can turn the switch off during a sensor outage.

Use a sensor that reports current battery power promptly. The freshness check detects missing
Home Assistant reports, not old measurements repeatedly republished by the source.
Delayed measurements can make the grid target oscillate despite the five-second settling period.

SOC protection, grid setpoint bounds, reduced feed-in limits and device limits still apply.
Actual battery power is not guaranteed to reach the requested target.

Compare the battery sign convention above with the [grid setpoint convention](../reference/grid-setpoints.md). See [Unexpected power readings](../troubleshooting.md#unexpected-power-readings) for checks to make when feedback falls back or the target differs from measured power.
