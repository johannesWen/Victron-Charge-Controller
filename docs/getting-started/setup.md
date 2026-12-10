# Initial setup

An entity is a Home Assistant sensor or control.
SOC means battery state of charge, as a percentage.
A setpoint is the power target sent to Victron.
RAM is temporary memory.
PV means power from solar panels.

Configure these fields during setup. Leave optional entity fields empty if you do not use them.

| Field | Required | Purpose or example entity |
| --- | --- | --- |
| Battery SOC sensor | Yes | Battery charge percentage. Example: GX Device - DC battery charge. |
| Victron ESS minimum SOC | No | Select the live GX minimum SOC to enable recovery charging in Auto and Manual when charging is allowed. |
| SOC recovery start offset | No | Start recovery this many whole percentage points below the GX minimum. Choose 1–4 points. The default is 2. |
| SOC recovery target offset | No | Finish recovery this many whole percentage points above the GX minimum. Choose 0–4 points. The default is 1. Choose 0 to finish at the minimum. Max SOC limits the buffer. If the GX minimum itself exceeds Max SOC, charging pauses at Max SOC. |
| AC power setpoint | Yes | Permanent idle target in watts. Example: GX Device - AC power setpoint. |
| AC grid setpoint | Yes | Temporary target in watts, stored in RAM. Example: GX Device - AC grid setpoint. |
| EPEX import price sensor | Yes | Current and forecast prices for buying electricity in ct/kWh or EUR/kWh. Example: EPEX Spot Data - Market Price. |
| EPEX export price sensor | No | Select a second EPEX sensor for selling electricity, or leave empty to use the import sensor for both directions. |
| Import and export price formulas | No | Adjust each direction's sensor price in ct/kWh. See [EPEX price formulas](../operating-guides/epex-price-formulas.md). |
| Max grid feed-in entity | Yes | Writable export limit in watts. Example: GX Device - ESS max feed-in power. |
| Maximum discharge power entity | No | Writable number in W that accepts `0` to prevent battery discharge and `−1` for unlimited discharge. Required for [Disable Discharge](../operating-guides/disable-discharge.md). |
| Grid consumption energy sensor | No | Total grid import in kWh, for [cost tracking](../operating-guides/cost-and-energy-tracking.md). |
| Grid feed-in energy sensor | No | Total grid export in kWh, for [revenue tracking](../operating-guides/cost-and-energy-tracking.md). |
| Grid consumer power sensor | No | Load in W or kW, such as an electric vehicle charger. See [Grid Consumer](../operating-guides/grid-consumer.md). |
| Battery power sensor | No | Battery power in W or kW: positive charging, negative discharging. See [Battery Power Control](../operating-guides/battery-power-control.md). |
| Grid power sensor | No | Net active power in W or kW across all controlled phases. Import is positive and export is negative. Battery Power Control uses this meter in the two Force modes and during scheduled charging or SOC recovery when Measured Grid Import Limit is on. The import limit also works with the grid meter alone. |
| Solar surplus sensor | No | Spare solar power in watts, for [solar charging and export](../operating-guides/battery-and-solar-control.md). |
| DC coupled PV feed in switch | No | Controls DC solar export in [reduced feed-in mode](../reference/grid-setpoints.md#grid-and-feed-in-limits). Example: GX Device - DC-coupled PV - feed in excess. |

Select different writable number entities for AC power setpoint and AC grid setpoint.
You can change entity selections under Settings → Devices & Services → Victron Charge Control → Configure.
No YAML configuration is needed.

Continue to [Verify your setup](verify.md).
