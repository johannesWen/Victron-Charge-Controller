# Services and entities

Read this when introducing an HA action or changing an entity used by automations or the [card](../frontend/backend-interfaces.md). The [action reference](../../docs/reference/actions.md) and [entity reference](../../docs/reference/entities.md) describe the public surface.

## Find the write path

| Intent | Registration and validation |
| --- | --- |
| Edit a schedule | [services.py](../../custom_components/victron_charge_control/services.py) registers schemas, resolves the loaded coordinator and passes HA call context into its mutators. Pair registration with removal. |
| Change mode or recover control | [GXRuntime](../../custom_components/victron_charge_control/victron/runtime.py) registers admin actions including `set_gx_mode`, `release_gx_stop`, `resume_gx_mode` and the response-only `gx_control_status`. Recovery checks direct operator context. |
| Capture evidence | [Recorder](../../custom_components/victron_charge_control/recording.py) registers admin actions for start, stop, status, markers and saving recent history. These share the [recording state machine](../diagnostics/recording.md) with the card. |

The schedule schema checks shape. [Coordinator methods](../../custom_components/victron_charge_control/coordinator.py) enforce semantics against current data. Use `set_slot_action` for a specific priced interval and reserve hour edits for their broader scope. Preserve context so a recorded setting change can be attributed correctly.

Both the mode select and GX mode action reach `async_set_mode`. Keep checks for pending migration, unreadable plan storage, latched stops and unresolved cleanup here. Release must match the current stop ID, and leaves control Off until a separate choice. A resume request must match the outstanding migration offer.

## State ownership

- [Sensors](../../custom_components/victron_charge_control/sensor.py) expose coordinator snapshots, including the target and its calculation. Keep them from the same update. Forecast sensors have their own coordinator. [GXConnection](../../custom_components/victron_charge_control/binary_sensor.py) reports connectivity independently of control readiness.
- [Numbers](../../custom_components/victron_charge_control/number.py) and [switches](../../custom_components/victron_charge_control/switch.py) restore settings via HA. [ControlModeSelect](../../custom_components/victron_charge_control/select.py) guards restoration against pending migration, a latch and cleanup. ActiveFixedPlanSelect reflects the stored plan and derives its choices from defined plans.
- [Text entities](../../custom_components/victron_charge_control/text.py) bridge tariff expressions and recurring hours. The [recalculation button](../../custom_components/victron_charge_control/button.py) delegates schedule work to the coordinator.
- [RecordingEntity](../../custom_components/victron_charge_control/recording_entity.py) is disabled by default and receives scalar updates by entry-specific dispatcher signal. Recorder errors must remain visible through a recorder outage.

Preserve entry-based unique IDs and translation keys across reloads. Review [action descriptions](../../custom_components/victron_charge_control/services.yaml), [strings](../../custom_components/victron_charge_control/strings.json) and [English translations](../../custom_components/victron_charge_control/translations/en.json) together with the Python behavior.

## Verification

Check [registration and action dispatch](../../tests/test_services.py), [test_calculation_from_same_snapshot and entity restoration](../../tests/test_entities.py), [test_user_release_rechecks_health_and_requires_separate_mode_action](../../tests/test_gx_actions.py), [fixed plan behavior](../../tests/test_fixed_plans.py) and [recording entity availability](../../tests/test_recording_entities.py).
