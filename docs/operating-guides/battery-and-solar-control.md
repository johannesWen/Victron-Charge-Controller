# Battery and Solar Control

SOC limits and SOC Hysteresis apply to both scheduled and forced actions. SOC Hysteresis is a buffer that prevents rapid switching at battery limits.
Charging stops at Max SOC and resumes below `Max SOC − SOC Hysteresis`.
Without a solar surplus sensor, discharge stops at Min SOC and resumes above `Min SOC + SOC Hysteresis`.

With a solar surplus sensor, the discharge target includes the average spare solar power over 15 minutes.
Battery protection follows these limits:

| Battery level | Discharge behavior |
| --- | --- |
| Falls to Min SOC | Switch from full discharge to solar-only export. |
| Falls to `max(0, Min SOC − SOC Hysteresis)` or below | End the active discharge and change Desired Action to Idle on the next control update without the normal action delay. |
| Recovers to Min SOC | Resume solar-only export. |
| Rises above `Min SOC + SOC Hysteresis` | Resume full discharge, which can continue down to Min SOC. |

At startup, discharge stays stopped below Min SOC.
With a solar sensor, it starts with solar-only export between Min SOC and the upper limit.
Full discharge starts only above that limit.
With zero hysteresis, discharge stops at or below Min SOC and resumes above it.

The solar average can exceed the power currently available and draw from the battery.
The lower cutoff limits this behavior. During Idle, the controller starts with Idle Setpoint, adds any [Grid Consumer](grid-consumer.md) adjustment, and applies the grid setpoint limits. For example, an Idle Setpoint of `0 W` with a `1,000 W` Grid Consumer adjustment requests `1,000 W` of import if the grid limits permit it. Other battery activity controlled by Victron can continue.

PV charging shares solar surplus between the battery and grid export.
PV Charging Battery Share sets the battery portion: `100` keeps all surplus, and `0` exports it all.
Grid and feed-in limits still apply.
PV charging requires a solar surplus sensor and follows the maximum SOC limit.
It does not depend on Charge Allowed or blocked charging hours.
Grid Consumer can request grid import during PV Charge or Idle.

See [Grid setpoints](../reference/grid-setpoints.md) for the limits that apply to solar charging and export.
