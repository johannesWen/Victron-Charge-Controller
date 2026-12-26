# Recording storage and recovery

Read this when changing recording formats, quotas or restart behavior. [Recorder](../../custom_components/victron_charge_control/recording.py) creates an entry-specific SQLite path under HA's private `.victron_charge_control` directory. The [controller plan](../../custom_components/victron_charge_control/persistence.py) has its own [persistence path](../architecture/state-and-persistence.md). A damaged recording must leave control and restored schedules usable.

## Commit one consistent view

[RecordingStore](../../custom_components/victron_charge_control/recording_store.py) owns settings, session summaries, compressed evidence and context indexes. A block holds up to 32 rows with a bounded decoded size. Its final sequence supports direct seeks. Pages can look up an earlier settings revision or decision without replaying the entire recording.

The recorder passes disk work to the HA executor. `_write` swaps the pending list before awaiting the append, allowing observations to continue. If incident history is prepended, the store rebases existing rows and indexes transactionally. The recorder must also shift rows and any gap that arrived during that write. Otherwise the first live sequence after the prefix can point to the wrong event.

## Space and retention

- The store checks the private directory's permissions, rejects symlinks and reserves free space for database work. Reclaiming old pages can itself require temporary space.
- `_cleanup` runs in the write transaction. It expires eligible sessions by end time, then removes the oldest eligible sessions until both count and occupied-page limits fit. Use occupied SQLite pages for the quota. Compressed evidence bytes omit indexes and other database overhead.
- Active, protected and currently written sessions are excluded from automatic deletion. Protected recordings count toward the limits and can block a new save. Explicit deletion requires confirmation. The recorder schedules cleanup at the next unprotected expiry even with the card closed.

## Restart decisions

[Entry setup](../integration/home-assistant.md) requests status, which loads the catalog. `valid_checkpoint` checks deadlines, counters and incident metadata. `_recover` checks block continuity even for completed recordings. For damaged evidence it exposes the contiguous readable prefix, marks unknown loss and preserves the original bytes. Unknown formats bypass reinterpretation and have a separate [original download](export-and-privacy.md) path.

| State found on load | Expected outcome |
| --- | --- |
| Valid unfinished manual session | Resume only the remaining original deadline. Record a restart gap with missed samples and unknown event loss. An incident extension cannot grant extra manual time after restart. |
| Expired or automatic session left open | Finalize as interrupted. Keep downtime separate from actual incident sampling. Restore remaining fault cooldowns from saved timestamps. |
| Damaged checkpoint | Retain recoverable evidence as interrupted and prevent a timer from starting on untrusted metadata. |
| Invalid history settings | Disable affected opt-ins if the saved bounds or dependencies cannot be validated. |

During HA shutdown `Recorder._write` checkpoints an unfinished timer with a null reason on disk. A deliberate stop finalizes it. On a failed append, preserve the last committed checkpoint and report loss. Never count uncommitted pending rows as available for export.

## Verification

Check [test_corrupt_middle_block_preserves_readable_prefix, retention pressure and recovery](../../tests/test_recording_storage.py), [test_restart_marks_automatic_gap_and_only_resumes_manual_deadline](../../tests/test_incidents.py), [untrusted storage locations](../../tests/test_recording.py) and [test_interrupted_finalization_exports_only_committed_evidence](../../tests/test_recording_export.py).
