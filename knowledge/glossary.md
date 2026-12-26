# Terms used in the controller

Use these distinctions when naming a field, tracing an incident or reviewing
a change. Follow the links for the code and tests behind each group.

## Control and evidence

| Term | Meaning |
| --- | --- |
| HA | Home Assistant, host of the integration and its config entry. |
| GX | Local Venus OS device exposing the installation over MQTT. |
| ESS | Energy Storage System. Its own limits and competing control modes affect what the installation can do. |
| Hub / reader | The library connection issues setting writes. A separate observer captures raw reports and requests targeted reads. See [transport](integration/gx-transport.md). |
| Mode / slot | Operator selection versus time-bounded scheduled intent. Neither guarantees dispatch. |
| Desired Action | Policy result published for the current inputs, such as Charge, Discharge or Idle. |
| Target Setpoint | Requested net grid power after policy calculations. Positive means import and negative means export. |
| Effective command | The value selected for a device setting after device constraints. Check send state separately. |
| Readback | A GX observation of a setting. Confirmation does not prove authorship or delivered watts. |
| Measured power | Power reported at a particular point such as battery or grid. Use the source and units for that point. |

Follow [one decision](architecture/control-cycle.md) and the [grid calculation](domain/grid-setpoints.md).

## Protection and ownership

| Term | Meaning |
| --- | --- |
| SOC | Battery state of charge in percent. Hysteresis and recovery offsets use percentage points. |
| Latch | State retained between boundaries. The same SOC can yield different actions depending on prior crossings. |
| SOC Recovery | A protective charging request with separate start and target conditions. See [recovery](domain/soc-recovery.md). |
| Permanent Idle | Persistent AC power setting used as the fallback beneath temporary control. |
| RAM setpoint | Temporary grid override needing refresh. A reported zero is distinct from an inactive override. |
| Discharge hold | Separate maximum discharge override. A zero limit holds discharge. Releasing a hold requires ownership evidence. |
| Off / Idle | Off stops active control and can leave cleanup obligations. Idle is an action within an active mode. |
| Watchdog / safety stop | Supervision detects loss of required conditions. A latched stop can persist after communication returns. |
| Cleanup | Outstanding work to safely release or restore controlled settings. It can outlive a session. |

Review [failure modes](safety/failure-modes.md) before interpreting missing, stale,
invalid, removed or inactive values as a number.

## Time, prices and evidence

- [Slot](domain/scheduling.md) means a half-open interval of instants. A local
  hour can span multiple priced slots or occur twice on a clock change.
- [EPEX](domain/pricing-and-tariffs.md) supplies source market prices. Effective
  import and export tariffs may differ. [Energy accounting](domain/energy-accounting.md)
  accumulates energy and money separately from planning.
- [Solar surplus and Solcast](domain/solar-and-forecasts.md) distinguish measured
  input for control from a forecast for the dashboard.
- [Recording](diagnostics/recording.md) means an integration-owned capture.
  The recent history buffer is volatile. HA Recorder also supports long-term
  statistics and has a different lifecycle.
