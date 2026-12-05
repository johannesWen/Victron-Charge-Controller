# Battery Power Control

Select the optional **Battery power sensor** (`battery_power_entity`) during integration setup,
or in Settings → Devices & Services → Victron Charge Control → Configure or Reconfigure.
The sensor must report W or kW, with **positive power for charging and negative power for discharging**.
Enable **Battery Power Control** in Overview → Settings or beside the power sliders in Settings → Charge / Discharge.
It defaults off and restores its on/off state after restart. No extra tuning parameters are needed.
The switch exposes `source_entity`, normalized `power_w`, and `feedback_status` attributes
(`disabled`, `inactive`, `waiting`, `active`, or `fallback`).
Without a configured sensor the card disables the toggle and explains how to configure it.

During regular Charge and full Discharge, including Force Charge and Force Discharge,
Charge Power and Discharge Power become desired battery watts while feedback is active.
Feedback does not apply to PV Charge, solar-only discharge at Min SOC, Idle, or Off.
The controller calculates:

`grid target = applied grid watts + desired signed battery watts − measured battery watts`

For example, `3000 W` applied grid, `2000 W` measured battery charging and `3000 W` desired
battery charging request `4000 W` grid. A discharge target uses negative desired battery watts.
Household loads, solar and consumer effects are already reflected in the reading, so active feedback
replaces the existing solar-surplus and Grid Consumer offsets for these actions; they are not added twice.
The overview calculation shows desired signed power as Setting and applied grid minus measured battery
as Battery feedback. Limits account for any clamp on the resulting target.

At startup, the controller uses legacy grid-only control until feedback is ready.
It uses each Home Assistant `last_reported` sample once and waits five seconds for settling after
a changed actuator write. An unchanged RAM keepalive does not restart this settling period.
Invalid, unavailable or stale readings (older than 120 seconds) fall back to grid-only control,
including the existing solar and Grid Consumer offsets. The control's tooltip shows this fallback and when it is
waiting for a baseline or settled reading; feedback recovers automatically when ready.
The configured switch remains turnable off during a sensor outage.

Use a sensor that reports current battery power promptly. The freshness check detects missing
Home Assistant reports, not old measurements repeatedly republished by the source.
Delayed measurements can make the grid target oscillate despite the five-second settling period.

SOC protection, grid setpoint bounds, reduced feed-in limits and device limits still apply.
Actual battery power is not guaranteed to reach the requested target.

Compare the battery sign convention above with the [grid setpoint convention](../reference/grid-setpoints.md). See [Unexpected power readings](../troubleshooting.md#unexpected-power-readings) for checks to make when feedback falls back or the target differs from measured power.
