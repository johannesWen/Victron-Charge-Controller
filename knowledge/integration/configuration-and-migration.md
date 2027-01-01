# Configuration and migration

Read this before adding a wizard field, changing the entry schema or modifying upgrade and replacement behavior. A saved connection, permission to resume and evidence of an outstanding override are separate decisions.

## Collect and validate settings

[GXConfigFlow](../../custom_components/victron_charge_control/victron/config_flow.py) handles [connection, trust and binding](gx-transport.md). [VictronChargeControlConfigFlow and GXOptionsFlow](../../custom_components/victron_charge_control/config_flow.py) share `_ControllerSettings` for prices and inputs. Trace a field through validation, the final review and `_settings` before changing defaults.

- Entry data carries the connection, binding, price sources, formulas, external sensors and recovery offsets. Power and idle limits and the Solcast preference go into options. The watchdog has its own options step.
- In the [five-step wizard](../../docs/getting-started/setup.md), `_review_fields` returns editable fields and the complete selection separately. A unique service ID (including `"0"`) survives without a selector. A lone meter still offers an opt-out. Keep saved alternatives when a target disappears. Recheck the candidate set before validating and saving the complete binding. Keep blockers and ESS conflicts visible outside the expandable readings.
- When a required selector needs an explicit choice, supply an empty `suggested_value` and no default. Otherwise HA can fill in the first option even though submitting an empty dictionary in a backend test fails validation. See [test_review_pins_unique_instances_and_explains_optional_capabilities](../../tests/test_gx_flow.py), [test_multiple_candidates_require_independent_selection](../../tests/test_gx_flow.py) and [test_new_candidate_before_submit_requires_review](../../tests/test_gx_flow.py).
- The phase count is editable for the phase sum. Keep saved topology when the field is hidden. Offer recovery when a minimum is available or recovery is already selected. Hide inactive offsets without deleting them from entry data.
- Use `DETAILS_PLACEHOLDERS` for expandable sections in the [wizard translations](../../custom_components/victron_charge_control/translations/en.json). Keep the heading and text translatable. Hassfest rejects literal HTML in translation files, even when quoted for ICU. Check the rendered form with the section both closed and open.
- `_sensor_errors` distinguishes power, energy and price units. A unitless price source needs usable interval data. Recheck sources after network waits and again when resuming an old Repair.
- A formula may change through a text entity while a form is open. `_merge_tariffs` preserves concurrent edits on untouched fields and reports conflicting changes. Pricing changes mark a replan for after restoration.

## Confirm the latest GX snapshot

- [Token pairing](../../custom_components/victron_charge_control/victron/trust.py) creates a revocable credential and may enable MQTT for paired devices. The capability check uses [inspect_gx](../../custom_components/victron_charge_control/victron/client.py), which closes both connections without writing ESS settings. An existing active controller can still refresh its own targets.
- `async_step_confirm` calls `_validate` after input edits, on a requested refresh and again on save. Reusing the closed step 2 reports would show expired [ESS checks after 15 seconds and power after 120 seconds](gx-transport.md#reading-a-report). Keep those runtime deadlines. Compare the newly validated guards and modes with what step 5 displayed. A change requires another review. An unchanged conflict allows monitoring only.
- Service changes return to step 2. Keep valid explicit choices, including the meter opt-out. Require a choice when a formerly automatic service becomes ambiguous. Carry price and input drafts back through validation. See [test_late_candidate_keeps_explicit_choices_and_draft_settings](../../tests/test_gx_flow.py).
- For the same installation, Settings and Hub4 instances, `_review_modes` uses the coordinator's current mode. [ControlModeSelect](../../custom_components/victron_charge_control/select.py) can restore it after reload if cleanup is complete and no stop or activation guard blocks it. A lower power range can clamp the restored settings. In [test_same_target_review_and_reload_resume_force_charge_at_lower_limit](../../tests/test_gx_replay.py), RAM requests move from 3,000 W to 0 W for cleanup and then to 1,234 W.
- New and migrated controllers start Off. Show a saved active v2 mode only as a separate offer. A replacement control target requires [prepare_replacement](../../custom_components/victron_charge_control/victron/runtime.py) and a new deliberate choice of mode. Never transfer outstanding cleanup to another actuator.

## Upgrade without accidental activation

[async_migrate_entry](../../custom_components/victron_charge_control/__init__.py) handles major version 1 and advances to minor 3. Older fixed History rates migrate per direction through [legacy_fixed_formula](../../custom_components/victron_charge_control/tariffs.py). Preserve existing formulas and distinguish zero from an invalid rate. A legacy entry without a GX binding enters `migration_pending`.

1. [ControlModeSelect](../../custom_components/victron_charge_control/select.py) captures the prior mode once. Effective control stays Off through cancellation and restart. [MigrationRepair](../../custom_components/victron_charge_control/repairs.py) hands off to reconfiguration and keeps the issue open.
2. [async_bind_entry](../../custom_components/victron_charge_control/migration.py) stages reviewed data and options in `pending_gx`. HA delays entry persistence. `_saved` verifies the matching checkpoint on disk before retiring old references. `_finish` checks the current entry, coordinator, schedule readiness and outstanding cleanup again.
3. If a legacy release remains, `async_review` checks fresh installation identity, binding and input sources. Adopting an owed hold requires explicit ownership evidence and a zero hold reading. An unavailable reading cannot establish ownership.
4. After reload, [ResumeRepair](../../custom_components/victron_charge_control/repairs.py) offers a previously active mode once. A forced mode needs extra confirmation. Declining stores Off in `previous_mode`. Presence of that key still blocks automated activation. [async_set_mode](../../custom_components/victron_charge_control/coordinator.py) consumes the offer after successful active selection. Resuming Auto preserves the restored intervals while an ordinary switch into Auto calculates a plan.

A [GX safety stop](gx-control.md) follows the separate [release action](services-and-entities.md). A migration offer cannot clear a stop.

## Keep rollback safe

Follow the [operator procedure](../../docs/getting-started/migration.md). An immediate v2 backup can restore an earlier active mode. The [archive rehearsal](../../dev/gx/rehearsal.md#backup-interruption-and-rollback) restarts v2 first and checks Off, edited and fixed slots, counters and Recorder before backup. Restoring that backup also removes later HA changes. A ZIP alone leaves migrated storage in place.

The rehearsal uses no-op v2 number entities. In the [v2.5.0 coordinator](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/custom_components/victron_charge_control/coordinator.py), `_step_apply_setpoint` can correct Idle and `_async_control_update` can apply feed-in settings even in Off. See `test_off_correction_precedes_feed_in_and_survives_its_failure` in [v2 RAM tests](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/tests/test_ram_setpoint.py). Isolate writes during restore and startup. Check the actual GX settings, credentials and any overrides separately before reconnecting one writer.

## Verification

Exercise [entry versions and zero rates](../../tests/test_init.py), [binding and trust changes](../../tests/test_gx_flow.py), [tariff migration and persistence](../../tests/test_tariffs.py) and [replacement cleanup](../../tests/test_gx_actions.py). Follow [test_migration_shows_choices_and_keeps_fixed_targets](../../tests/test_gx_migration.py) from Repairs through the final save. For interruption cases see [test_failed_mapping_readback_stays_off_through_websocket_and_shutdown, test_null_hold_cannot_authorize_old_release and test_resume_auto_preserves_intervals_until_replan](../../tests/test_gx_migration.py).
