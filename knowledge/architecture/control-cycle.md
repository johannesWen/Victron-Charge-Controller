# Control cycle

Read this when a schedule, the displayed action and a GX observation disagree. Follow one decision from a report or edit to a measured response. Each stage answers a different question.

```mermaid
flowchart TD
    GX[GX observer] --> R[GXRuntime._report]
    R --> S[Coordinator.gx_report]
    S -->|SOC or relevant power| T[gx_tick]
    Timer[Runtime timer] -->|Every 5 s| T
    Timer -->|Every 100 ms| C[Control.tick]
    R -->|After coordinator sees report| C
    HA[HA refresh] --> U[_async_control_update]
    U --> D[_dispatch]
    T --> D
    D --> A[_step_decide]
    A --> E[ActionDemand.evaluate]
    E --> P[resolve_published_action]
    P --> W[Feedback and setpoint calculation]
    W --> B[Targets and Control.select]
    B -->|Accepted for evaluation| C
    C --> G{Authority and ownership clear?}
    G -->|No| N[Withhold writes]
    G -->|Active and eligible| L[Check feed-in setting]
    L --> F[Verify permanent Idle]
    F -->|Pending| H[Maintain or release an owned hold]
    H -->|If due| M
    L -->|If changed and allowed| M
    G -->|Off with obligations| O[Attempt owned cleanup]
    F -->|Verified and active RAM due| M[Commands.send]
    O --> M
    M -->|Hub setter| Device[GX]
    Device -->|Independent reports| GX
```

The diagram follows the active RAM path and the settings that can change while
permanent Idle is pending. See [GX control](../integration/gx-control.md) for
other roles. A stop on missing SOC can still permit owned cleanup when session,
storage, guards and ownership allow it. See `Control.tick` and
`test_owned_hold_refresh_and_release_do_not_wait_for_idle_verification`
in [control tests](../../tests/test_gx_control.py).

## Follow the evidence

1. **What is due?** The [coordinator](../../custom_components/victron_charge_control/coordinator.py) combines the current slot, control mode, permissions and recovery state in `_action_demand`. An upcoming slot in the saved plan alone cannot authorize an action.
2. **What is eligible now?** [Decision helpers](../../custom_components/victron_charge_control/decision.py) apply [SOC protection](../domain/soc-protection.md) and action confirmation. A paused grid charge can still change the result to Idle in `_dispatch`. Idle in an active mode can include a Grid Consumer offset.
3. **What did we request?** `_dispatch` packages the [net grid target](../domain/grid-setpoints.md) and separate setting requests into `Targets`. A mode accepted by [Control.select](../../custom_components/victron_charge_control/victron/control.py) can still be waiting for storage, fresh evidence or a safe fallback.
4. **What reached the device?** Compare the requested and effective values in [command evidence](../../custom_components/victron_charge_control/victron/commands.py) with the independent observation. A matching value establishes readback only. Check grid and battery measurements separately in [GX status](../../custom_components/victron_charge_control/victron/status.py).

The [coordinator](../integration/coordinator.md) can revise a decision while a save is in progress. [GX control](../integration/gx-control.md) also advances on reports and timer ticks without waiting for HA to rebuild the dashboard snapshot. See [failure modes](../safety/failure-modes.md) when a write is missing.

## Verification

Trace `test_paired_feedback_then_phase_loss_pauses_grid_charge` in [GX replay](../../tests/test_gx_replay.py) for a change from Charge to Idle. Compare `test_migrated_auto_stop_and_separate_resume` in the [stop rehearsal](../../tests/test_gx_stop_rehearsal.py) for a stop that survives restored connectivity.
