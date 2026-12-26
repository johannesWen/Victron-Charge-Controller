# SOC protection and hysteresis

Read this before changing charge cutoffs, discharge stages or restart timing. Reproduce the sequence of state of charge (SOC) readings, including startup and direction of travel. A single reading inside a hysteresis band cannot tell you which action is safe.

For a settings change trace `soc_hysteresis` in [number.py](../../custom_components/victron_charge_control/number.py)
and its [default](../../custom_components/victron_charge_control/const.py).
The range is 0–20 percentage points in steps of one, default 2.
Check the [operator guide](../../docs/operating-guides/battery-and-solar-control.md)
and [card help](../../frontend/src/victron-charge-controller-card.js) alongside the rule.

## Charge and discharge have separate memory

[decision.py](../../custom_components/victron_charge_control/decision.py) defines `SocHysteresisState`, `charge_block_transition` and `update_soc_hysteresis`. Let `H` denote hysteresis in percentage points. Charge and PV Charge stop at or above Max SOC. Only a reading **strictly below** `Max SOC - H` clears the upper latch. A missing reading or equality at the release boundary retains the latch.

The diagram shows discharge eligibility with a **configured** solar surplus sensor. Each arrow describes a new reading. A jump across several stages takes the most restrictive applicable cutoff on the way down and can restore full eligibility directly on the way up.

```mermaid
stateDiagram-v2
    [*] --> Blocked
    Blocked --> SurplusOnly: SOC >= Min and SOC > cutoff and SOC <= Min + H
    Blocked --> Full: SOC > Min + H
    SurplusOnly --> Full: SOC > Min + H
    Full --> SurplusOnly: cutoff < SOC <= Min
    Full --> Blocked: SOC <= cutoff
    SurplusOnly --> Blocked: SOC <= cutoff
```

Here `cutoff = max(0, Min SOC - H)`. At zero hysteresis the cutoff wins at Min SOC. Without a surplus sensor the blocked state begins at or below Min SOC and persists until SOC exceeds `Min SOC + H`. Startup is conservative. Full discharge first becomes eligible above that upper boundary.

The two lower flags in `SocHysteresisState` have different jobs. The block removes Discharge eligibility. Solar-only keeps the action but removes the battery term from [the setpoint](grid-setpoints.md). If samples expire, the [surplus contribution](solar-and-forecasts.md) falls to zero. A lagging average can still exceed actual sunlight, which explains the lower cutoff.

## Keep observation and publication distinct

In [coordinator.py](../../custom_components/victron_charge_control/coordinator.py), `gx_report` records crossings even while Off or waiting for setup. `ActionDemand.evaluate` returns Idle and preserves latches on missing SOC. Also check GX safety handling when a critical reading fails.

`resolve_published_action` stops a blocked direction immediately and clears pending transitions. A sensor-driven restart needs sustained eligibility. Keep `_observe_soc` and `_apply_charge_confirmation` in the path so a short interruption between control updates resets the right timer. See [recovery checkpoints](soc-recovery.md) for stops that survive a restart.

## Verification

- [Discharge stages](../../tests/test_discharge_stages.py) cover `test_conservative_startup`, `test_zero_hysteresis_cutoff_wins` and `test_solar_only_reduction_bypasses_deadband_and_retries`.
- [Coordinator tests](../../tests/test_coordinator.py) include `test_invalid_soc_preserves_hysteresis` and `test_invalid_soc_at_refresh_preempts_charge`.
- [Recovery tests](../../tests/test_soc_recovery.py) exercise `test_max_soc_restart_requires_uninterrupted_demand_across_control_ticks` and `test_off_retains_lower_soc_crossing_until_above_hysteresis`.
