# Configuration and migration

Read this before adding a wizard field, changing the entry schema or modifying upgrade and replacement behavior. A saved connection, permission to resume and evidence of an outstanding override are separate decisions.

## Collect and validate settings

[GXConfigFlow](../../custom_components/victron_charge_control/victron/config_flow.py) handles [connection, trust and binding](gx-transport.md). [VictronChargeControlConfigFlow and GXOptionsFlow](../../custom_components/victron_charge_control/config_flow.py) share `_ControllerSettings` for prices and inputs. Trace a field through validation, the final review and `_settings` before changing defaults.

- Entry data carries the connection, binding, price sources, formulas, external sensors and recovery offsets. Power and idle limits and the Solcast preference go into options. The watchdog has its own options step.
- `_sensor_errors` distinguishes power, energy and price units. A unitless price source needs usable interval data. Recheck sources after network waits and again when resuming an old Repair.
- A formula may change through a text entity while a form is open. `_merge_tariffs` preserves concurrent edits on untouched fields and reports conflicting changes. Pricing changes mark a replan for after restoration.
- A replacement control target requires [prepare_replacement](../../custom_components/victron_charge_control/victron/runtime.py) and a new deliberate choice of mode. Avoid transferring outstanding cleanup to another actuator.

## Upgrade without accidental activation

[async_migrate_entry](../../custom_components/victron_charge_control/__init__.py) handles major version 1 and advances to minor 3. Older fixed History rates migrate per direction through [legacy_fixed_formula](../../custom_components/victron_charge_control/tariffs.py). Preserve existing formulas and distinguish zero from an invalid rate. A legacy entry without a GX binding enters `migration_pending`.

1. [ControlModeSelect](../../custom_components/victron_charge_control/select.py) captures the prior mode once. Effective control stays Off through cancellation and restart. [MigrationRepair](../../custom_components/victron_charge_control/repairs.py) hands off to reconfiguration and keeps the issue open.
2. [async_bind_entry](../../custom_components/victron_charge_control/migration.py) stages reviewed data and options in `pending_gx`. HA delays entry persistence. `_saved` verifies the matching checkpoint on disk before retiring old references. `_finish` checks the current entry, coordinator, schedule readiness and outstanding cleanup again.
3. If a legacy release remains, `async_review` checks fresh installation identity, binding and input sources. Adopting an owed hold requires explicit ownership evidence and a zero hold reading. An unavailable reading cannot establish ownership.
4. After reload, [ResumeRepair](../../custom_components/victron_charge_control/repairs.py) offers a previously active mode once. A forced mode needs extra confirmation. Declining stores Off in `previous_mode`. Presence of that key still blocks automated activation. [async_set_mode](../../custom_components/victron_charge_control/coordinator.py) consumes the offer after successful active selection. Resuming Auto preserves the restored intervals while an ordinary switch into Auto calculates a plan.

A [GX safety stop](gx-control.md) follows the separate [release action](services-and-entities.md). A migration offer cannot clear a stop.

## Verification

Exercise [entry versions and zero rates](../../tests/test_init.py), [binding and trust changes](../../tests/test_gx_flow.py), [tariff migration and persistence](../../tests/test_tariffs.py) and [replacement cleanup](../../tests/test_gx_actions.py). For interruption cases see [test_failed_mapping_readback_stays_off_through_websocket_and_shutdown, test_null_hold_cannot_authorize_old_release and test_resume_auto_preserves_intervals_until_replan](../../tests/test_gx_migration.py).
