# Victron Charge Controller knowledge

Start with the task below or search this page for the file you are editing.
Read one route, then follow its evidence links. [Terms](glossary.md) distinguish
requested actions, settings, observed values and power. [System overview](architecture/overview.md)
shows which component owns each step.

This tree describes the native GX code on this branch. For the stable v2
guides and the upgrade boundary see the [project README](../README.md).
Use [operator docs](../docs/index.md) for user workflows and
[development instructions](../dev/README.md) for runnable setup.

## Choose a task

For changes affecting hardware control, timing, scheduling or restored state,
start with [invariants](safety/invariants.md), [failure modes](safety/failure-modes.md)
and the [change checklist](safety/change-checklist.md). Use the
[test map](testing/test-map.md) to select focused checks.

| Task | Read in order |
| --- | --- |
| Trace a target from input to command | [Control cycle](architecture/control-cycle.md) → [Coordinator](integration/coordinator.md) → [GX control](integration/gx-control.md) |
| Change a mode or permission | [Modes](domain/operating-modes.md) → [Control cycle](architecture/control-cycle.md) |
| Adjust a cutoff, hysteresis or missing SOC handling | [Protection](domain/soc-protection.md) → [Recovery](domain/soc-recovery.md) → [Coordinator](integration/coordinator.md) |
| Change power limits, feedback, Grid Consumer or export | [Grid setpoints](domain/grid-setpoints.md) → [GX control](integration/gx-control.md) |
| Edit a fixed plan, quarter hour or repeated local hour | [Scheduling](domain/scheduling.md) → [UTC decision](decisions/0004-utc-schedule-intervals.md) → [Card interfaces](frontend/backend-interfaces.md) |
| Investigate a restart or unexpected replan | [State and persistence](architecture/state-and-persistence.md) → [Recovery](domain/soc-recovery.md) |
| Change formulas, prices or cost statistics | [Pricing](domain/pricing-and-tariffs.md) → [Accounting](domain/energy-accounting.md) |
| Change solar inputs or the Plan forecast | [Solar and forecasts](domain/solar-and-forecasts.md) → [Card](frontend/architecture.md) |
| Change MQTT connections, discovery or telemetry | [Transport](integration/gx-transport.md) → [Reader decision](decisions/0002-independent-mqtt-reader.md) → [Simulator](testing/gx-simulator.md) |
| Diagnose lost authority, a watchdog stop or a stale readback | [GX control](integration/gx-control.md) → [Failure modes](safety/failure-modes.md) |
| Change setup, pairing or upgrade | [HA lifecycle](integration/home-assistant.md) → [Migration](integration/configuration-and-migration.md) |
| Add a service, entity or setting | [HA surface](integration/services-and-entities.md) → [Card interfaces](frontend/backend-interfaces.md) |
| Add a view or dashboard control | [Frontend and build](frontend/architecture.md) → [Interfaces](frontend/backend-interfaces.md) → [Release checks](development/ci-and-release.md) |
| Capture a new signal or trigger | [Diagnostics](diagnostics/architecture.md) → [Recording](diagnostics/recording.md) → [Privacy](diagnostics/export-and-privacy.md) |
| Handle storage pressure, restart or download | [Storage](diagnostics/storage-and-recovery.md) → [Exports](diagnostics/export-and-privacy.md) |
| Reproduce an incident | [Test strategy](testing/strategy.md) → [Simulator](testing/gx-simulator.md) → [Regression recipe](../docs/reference/diagnostics-regression.md) |
| Prepare a development environment or update dependencies | [Environment and conventions](development/environment.md) → [GX compatibility](../dev/gx/compatibility.md) |
| Prepare a release | [CI and release](development/ci-and-release.md) → [Full audit](maintenance/audit.md) |

## Start from a file

Python paths below are relative to [the integration](../custom_components/victron_charge_control/).
For an unfamiliar cross-cutting change check [decisions](decisions/README.md)
and [known pitfalls](pitfalls/README.md) before simplifying a boundary.

| File or directory | Topic |
| --- | --- |
| `__init__.py`, `repairs.py`, `migration.py`, either `config_flow.py` | [Lifecycle](integration/home-assistant.md) and [migration](integration/configuration-and-migration.md) |
| `coordinator.py`, `decision.py` | [Coordinator](integration/coordinator.md) and [control cycle](architecture/control-cycle.md) |
| `victron/client.py`, `metrics.py`, `trust.py`, `discovery.py` | [Transport](integration/gx-transport.md) |
| `victron/commands.py`, `control.py`, `availability.py`, `runtime.py` | [GX control](integration/gx-control.md) and [safety](safety/invariants.md) |
| `schedule.py`, `planning.py`, `persistence.py` | [Scheduling](domain/scheduling.md) and [restore](architecture/state-and-persistence.md) |
| `tariffs.py`, `price_formula.py`, `epex.py`, `energy.py` | [Prices](domain/pricing-and-tariffs.md) and [accounting](domain/energy-accounting.md) |
| `forecast.py`, `solar.py` | [Solar](domain/solar-and-forecasts.md) |
| Platform modules, `services.py`, `services.yaml`, translations | [Services and entities](integration/services-and-entities.md) |
| `websocket_api.py`, `victron/status.py`, `frontend/src/`, `static/` | [Interfaces](frontend/backend-interfaces.md) and [build](frontend/architecture.md) |
| `measurements.py`, `recorded_decisions.py`, `gx_trace.py`, `incidents.py`, `recent_history.py`, `recording*.py` | [Diagnostics](diagnostics/architecture.md) and [storage](diagnostics/storage-and-recovery.md) |
| `diagnostics.py`, `marker_api.py`, `export_*.py` | [Privacy](diagnostics/export-and-privacy.md) |
| `tests/`, `dev/gx/`, `frontend/test/` | [Test map](testing/test-map.md) |
| `.github/`, `manifest.json`, `hacs.json` | [Release](development/ci-and-release.md) |

## Maintain this map

Follow [AGENTS.md](../AGENTS.md) for the workflow. Use the
[authoring guide and templates](maintenance/contributing.md) to capture durable
changes and the [audit instructions](maintenance/audit.md) to check existing knowledge.
