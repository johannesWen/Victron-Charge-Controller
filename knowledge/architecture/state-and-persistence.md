# State and persistence

Read this before adding a setting, changing stored schedules or investigating behavior that appears only on reload. Identify which component owns the state and what must be available before the first control update.

## Find the owner

| State | Where to follow it |
| --- | --- |
| GX binding, market sources, formulas and options | [Config flow](../../custom_components/victron_charge_control/config_flow.py) and the config entry. Live tariff changes can update entry data before the plan is saved. |
| Mode, switches, numbers and replan hours | Home Assistant entity restore in [select.py](../../custom_components/victron_charge_control/select.py), [switch.py](../../custom_components/victron_charge_control/switch.py), [number.py](../../custom_components/victron_charge_control/number.py) and [text.py](../../custom_components/victron_charge_control/text.py). Preserve the distinction between an empty hour list and a missing value. |
| Effective slots, blocked hours, fixed plans and recovery | The per-entry [ScheduleStore](../../custom_components/victron_charge_control/persistence.py). The coordinator adds the underlying fixed plan snapshot, tariff coverage, recovery and migration fields to the basic payload. |
| Cost and energy totals | [Restore sensors](../../custom_components/victron_charge_control/sensor.py) own totals and [source-specific baselines](../domain/energy-accounting.md). |
| GX control obligations | [GX runtime](../../custom_components/victron_charge_control/victron/runtime.py) uses a separate atomic Store. Check `_control_store`, `control_target` and `_read_control_state` for the entry, optional epoch and target identity. Never transfer outstanding cleanup to an unrelated binding. |
| Diagnostic recordings | [RecordingStore](../../custom_components/victron_charge_control/recording_store.py) owns recording sessions separately from control restoration. |

## Restore in order

`ControlModeSelect` restores a valid mode only when migration, manual activation,
a latched stop and pending cleanup are all absent. `ActiveFixedPlanSelect`
reflects the schedule Store. The recovery checkpoint preserves a Max SOC stop
inherited from recovery. Ordinary latch history is not fully persisted.

[async_setup_entry](../../custom_components/victron_charge_control/__init__.py) starts the runtime, forwards platforms and attaches the coordinator before coordinator setup. In [coordinator.py](../../custom_components/victron_charge_control/coordinator.py), `_suspend_save` prevents early entity callbacks from overwriting the plan. `_async_load_schedule` restores under the control lock, checks migration obligations and prepares pending [tariff changes](../domain/pricing-and-tariffs.md). Ordinary startup preserves Auto edits. Background forecast work follows initial control.

Distinguish three storage outcomes.

- A genuinely absent Store preserves state already restored by entities. A stored dictionary containing empty lists can deliberately clear them.
- Valid envelopes can contain malformed slots. `deserialize_slots` filters them individually. Version 1 migration expands dated local hours to UTC intervals while copying unrelated recovery fields. Version 2 preserves quarter-aligned fragments left by [slot edits](../domain/scheduling.md).
- An unreadable Store, including a file Home Assistant moved aside as corrupt, blocks control and default writes. `_async_restore_schedule` retains the failure for retry. Keep observing SOC during the outage so [recovery restoration](../domain/soc-recovery.md) honors intervening cutoffs.

## Save without losing concurrent edits

`_async_save_schedule` constructs the payload **inside** `_store_lock`. Moving construction earlier allows an older queued edit to overwrite a newer hold or recovery checkpoint. Review both `build_plan_payload` and `_apply_stored_plan` when adding fields. A verified save checks readback because a write can fail without raising. During Home Assistant stopping, buffered reads cannot prove durable storage.

`async_shutdown` suspends new routine saves, removes listeners, retries a failed restore and observes SOC before draining accepted saves. It also checks dirty recovery and outstanding tariff work. Transient battery corrections and Grid Consumer offsets must be rebuilt from current observations.

## Verification

- [Coordinator tests](../../tests/test_coordinator.py) include `test_text_entity_setter_during_setup_does_not_clobber_store` and `test_setup_does_not_replan_in_auto_mode`.
- [Interval migration](../../tests/test_price_intervals.py) covers `test_real_store_v1_migration_retains_recovery_and_expands_dst` and `test_v2_restart_and_fixed_overlay_retraction`.
- [GX history](../../tests/test_gx_history.py) includes `test_corrupt_storage_blocks_control_and_default_overwrite_across_reload` and `test_interrupted_transfer_retries_without_early_or_duplicate_cleanup`.
- [Tariff races](../../tests/test_tariffs.py) cover `test_restore_keeps_later_slot_edit_after_tariff_write_during_unload`.
