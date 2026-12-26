# How the controller fits together

Start here when a change crosses modules. One [Home Assistant config entry](../../custom_components/victron_charge_control/manifest.json)
connects to one local Venus OS GX. The integration owns policy, persistence and
command verification. The card presents evidence and requests edits through HA.
It can disappear without stopping the controller or an active recording.

```mermaid
flowchart LR
    Price[EPEX and tariff settings] --> Plan[Planning and saved schedule]
    Plan --> Policy[Coordinator and decision helpers]
    Inputs[HA inputs and operator edits] --> Policy
    Device[GX] -->|MQTT reports| Reader[Observation channel]
    Reader -->|SOC and power| Policy
    Reader -->|Freshness and readback| Control[GX control]
    Policy -->|Targets| Control
    Control -->|Commands via Hub| Device
    Policy -->|State| HA[Entities and HA APIs]
    Control -->|Status| HA
    Policy -.-> Evidence[Passive recording]
    Control -.-> Evidence
    Evidence -->|Filtered investigation| HA
    HA --> Card[Dashboard]
    Card -->|Actions| Inputs
```

## Find the owner

| Question | Boundary |
| --- | --- |
| Who can activate control? | [HA setup and migration](../integration/configuration-and-migration.md) establish identity and consent. A discovered device grants neither. |
| Which slot is due? | [Scheduling](../domain/scheduling.md) selects intervals. [Restoration](state-and-persistence.md) keeps saved edits across ordinary restarts. |
| Is the action permissible? | [Modes](../domain/operating-modes.md), [SOC](../domain/soc-protection.md) and [policy state](../integration/coordinator.md) decide with current inputs. |
| Can the controller send a value? | [GX control](../integration/gx-control.md) checks readiness, ownership and feedback from [transport](../integration/gx-transport.md) independently of a displayed target. |
| What did an operator see? | [HA entities](../integration/services-and-entities.md) and [card data](../frontend/backend-interfaces.md) can have different update times. Use [recordings](../diagnostics/architecture.md) for historical transitions. |

## Three timelines

- A planning horizon changes with source prices, local-day boundaries and edits.
  A saved slot describes intent at a future instant.
- The [control cycle](control-cycle.md) reacts to reports, timers and changes
  while HA may still be awaiting storage. Preserve ordered evidence across those waits.
- The card and diagnostics observe selected snapshots and events. A sampled chart
  can miss a short-lived transition. A matching command readback cannot establish
  who wrote the value or how much power flowed.

For a new control, trace its input through validation, storage, policy, output,
readback, failure handling and UI. For a display-only input such as a
[forecast](../domain/solar-and-forecasts.md), keep its availability outside control eligibility.

## Verification

Trace one command in [GX replay](../../tests/test_gx_replay.py), then compare
[recording enabled and disabled](../../tests/test_diagnostics_control.py).
Use the [test map](../testing/test-map.md) to choose tests on both sides of
any boundary that changed.
