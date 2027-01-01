# Coordinator and decision engine

Read this before changing when settings take effect, how reports trigger a decision or what the dashboard displays. [VictronChargeControlCoordinator](../../custom_components/victron_charge_control/coordinator.py) owns mutable policy state and the HA snapshot. [Control](../../custom_components/victron_charge_control/victron/control.py) owns actuator safety and command verification.

## Startup and scheduling

[async_setup_entry](../../custom_components/victron_charge_control/__init__.py) starts [GXRuntime](../../custom_components/victron_charge_control/victron/runtime.py), forwards platforms, attaches the coordinator and then runs its `async_setup`. This order gives `attach` restored Idle and grid bounds. It passes only the current session’s buffered SOC and configured minimum reports to `gx_replay_soc`. A reconnect during the plan read replays a new session with no inherited raw readings. Interrupting SOC availability restarts any pending Max SOC confirmation. A peak followed by a lower reading can still block charging.

`_async_load_schedule` checks the plan and any legacy release evidence before calling `Control.finish_restore`. A failed plan read suppresses dispatch and leaves the next full refresh to retry after at least five seconds. Keep saves suspended during platform restoration so defaults cannot replace a [stored schedule](../architecture/state-and-persistence.md).

| Trigger | Path and responsibility |
| --- | --- |
| SOC or bound minimum report | `gx_report` observes transitions even during startup. Once ready, `gx_tick` makes a synchronous decision before the runtime advances control again. |
| Battery or grid report | Reevaluate promptly when import limiting or battery control uses feedback. [Three-phase batching](../domain/grid-setpoints.md#trace-asynchronous-charge-reports) affects the control total while the individual GX readings remain observable. Cumulative energy reports request a full refresh. |
| Runtime timer | `GXRuntime._tick` calls `gx_tick` every five seconds. This remains independent of the HA refresh debounce and the more frequent safety checks. |
| Watched HA state or minute boundary | The state listener calls `gx_tick` and requests a refresh. The minute listener requests a refresh. `_async_control_update` samples solar, dispatches when ready, loads prices for display, expires slots and updates accounting. |
| Mode selection | `async_set_mode` checks readiness, unresolved stops, migration and restoration. Entering Auto normally recalculates the plan. `async_refresh_operator_control` observes SOC and dispatches before awaiting persistence and a refresh. |

## Where to change a decision

- **Eligibility.** `_determine_action(publish=True)` samples SOC and [recovery](../domain/soc-recovery.md), builds demand and applies the returned latches. In [decision.py](../../custom_components/victron_charge_control/decision.py), `ActionDemand.evaluate` prefers eligible recovery charging, then PV charging, then ordinary charging. A blocked recovery target yields Idle. Otherwise eligible discharge can follow when charging is unavailable. Even the default `publish=False` path can update latches and recovery state.
- **Timing.** `_publish_demand` evaluates previous and current controls against the same sample so an unrelated edit cannot skip restart confirmation. `resolve_published_action` returns the new debounce state. Keep immediate protective stops separate from sensor-driven restarts, which require [30 seconds by default](../../custom_components/victron_charge_control/const.py) after Max SOC releases.
- **Power.** `_step_decide` captures price and settings, evaluates the action, samples feedback and checks measured import before `_compute_setpoint` delegates to `compute_setpoint`. `_dispatch` selects hold independently of the final action and can bypass deadband for protective changes. `_ram_sent` references actual bounded sends for feedback.
- **Publication.** `gx_tick` replaces control fields on the existing `ChargeControlData`. The full refresh holds `_control_lock` but a report can supersede its dispatch during `await self._control.flush()`. Read `_latest_dispatch` after the wait. `gx_notify` propagates a latched stop back to the coordinator.

## Verification

Use `test_platform_restore_refresh_waits_for_permission_and_stored_plan` and `test_protective_edit_preempts_pending_charge_during_refresh_cooldown` in [next-tick tests](../../tests/test_next_tick.py). Check `test_maximum_crossing_during_setup_belongs_to_its_session` in [GX policy](../../tests/test_gx_policy.py) and `test_established_charge_slots_observe_cutoffs_between_control_ticks` in [SOC recovery](../../tests/test_soc_recovery.py).
