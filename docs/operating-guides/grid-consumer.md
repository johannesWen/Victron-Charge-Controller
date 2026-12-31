# Grid Consumer

Grid Consumer adjusts the power target for a load such as an electric vehicle charger.
Use a sensor for a load already included in Victron ESS consumption.
For several loads, select a sensor that reports their total power.

To enable it:

1. Open the integration configuration.
2. Select Grid consumer power sensor.
3. Turn on Grid Consumer under Settings → Charge / Discharge in the card, below Disable Discharge.

Grid Consumer defaults to off and remembers its state after a restart.
It works in Auto, Manual, Force Charge, and Force Discharge, including Idle and PV Charge actions.
It does not apply in Off mode. Active Battery Power Control replaces this offset during Charge and full Discharge; other actions and feedback fallback keep the behavior below.

The controller subtracts current solar surplus from the load and adds any remaining demand to the grid target.
It then applies grid and feed-in limits.
Without a valid solar reading, it adds the full load.
With an invalid consumer reading, it removes the adjustment. The card lets you turn Grid Consumer off and waits for a valid reading before allowing you to turn it on again.

For example, a `3,000 W` load with `2,000 W` of solar surplus adds `1,000 W` to the target.
Without solar surplus, a `3,000 W` charging target plus a `3,000 W` load requests `6,000 W`.
The default Max Grid Setpoint caps this at `5,000 W`.
A `−2,000 W` discharge target plus a `3,000 W` load requests `1,000 W` of import before limits.

Load changes take effect after a fixed five-second delay.
Later readings update the value without restarting the delay.
Turning Grid Consumer off, selecting Off mode, or losing a valid load reading removes the adjustment without this delay.

Grid Consumer changes the requested power target. It does not guarantee that the battery will not supply the load.

See [Grid setpoints](../reference/grid-setpoints.md) for units, sign conventions, and limits.
