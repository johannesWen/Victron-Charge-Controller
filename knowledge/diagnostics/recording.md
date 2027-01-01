# Recording and incident detection

Read this before changing sampling, markers, ring history or automatic capture. [Recorder.execute](../../custom_components/victron_charge_control/recording.py) is shared by administrator actions and the [dashboard commands](../../custom_components/victron_charge_control/websocket_api.py). Opening another card observes the same entry-owned session.

## Capture and loss

Card configuration persists shared defaults. Starting through an HA action can override the timed session's options. Only one live recording can run. [INTERVALS](../../custom_components/victron_charge_control/recording_store.py) sets High Detail, Standard and Long Term samples to 1, 5 and 30 seconds. Changes, commands and decisions can arrive between any two samples.

- `_tick` aligns work to the monotonic start. A late tick can take one current sample. Count earlier missed intervals as dropped and preserve `expected_samples = samples + dropped_samples`.
- `_event` timestamps the observation immediately and schedules a shared writer. At the pending limit, record lost events separately from missed samples. `_flush_gap` makes the interval visible. A high sample percentage can hide missing command events.
- Status can return while a write stalls. Markers use action time and stop ends observation before waiting for a locked writer. Finalization checks session identity so an old task cannot complete a newer session.
- The [ring](../../custom_components/victron_charge_control/recent_history.py) retains immutable frames in memory. Age and memory limits can shorten coverage. Eviction folds earlier readings and decision context into the next baseline. Saving takes a non-destructive snapshot. The ring itself starts empty after restart.

## Which incidents start a recording?

[IncidentRules.observe](../../custom_components/victron_charge_control/incidents.py) runs on the shared stream when automatic recording is enabled. Positive prehistory requires a ring covering the requested minutes. The actual history may be shorter just after arming. Arming with zero prehistory alone cannot retain private notes.

| Rule group | Boundary worth testing |
| --- | --- |
| Watchdog, connection, conflict and required inputs | Compare transitions against prior safety state. Only compare required-input loss while both observations are connected. |
| Verification | A repeated failure for the same role triggers capture. Confirmation or verified recheck clears the remembered failure. |
| Optional cycling rules | Six action changes or six alternating target steps of at least 500 W within 120 seconds. Missing dispatch and ordinary SOC protection reset the pattern. |
| Optional feedback and import rules | Fallback must persist for 30 seconds. For import excess, limiting must be enabled and control active. Three distinct readings must each exceed the ceiling by at least 250 W and span at least ten seconds. A gap over 30 seconds restarts the count. |

`_capture` groups near-simultaneous triggers, including verification failure and a resulting watchdog stop. A fresh fault joins an existing recording or starts an automatic one. The first incident can prepend missing history without duplicating live rows. Additional faults can extend sampling up to one hour of automatic capture or 30 extra minutes on a manual recording.

[Cooldowns](../../custom_components/victron_charge_control/incidents.py) tracks an expiry per fault. Repeats and recoveries inside that window stay linked to the original session. A follow-up after completion inserts a cooldown gap, preserving the actual sampled duration. Repeats leave the original expiry intact.

[Findings](../../custom_components/victron_charge_control/recording_analysis.py) evaluates filtered evidence later for the requested interval. Its rule version, severity totals and bounded findings list belong to the report. Gaps reset pattern history. Changing these rules cannot arm a live trigger.

## Verification

[Chart point tests](../../tests/test_recording_chart.py) check the 100-command limit in `test_command_limit_retains_older_selection_and_latest_transitions`. Wait for the last observed RAM value and pending HA tasks after each batch, then check for zero dropped events. Otherwise an overloaded recorder can discard the evidence before the chart reads it.

Use [test_backpressure_sheds_events_and_status_stays_responsive](../../tests/test_recording.py), [test_overlapping_capture_keeps_one_stream](../../tests/test_recent_history.py), [test_manual_overlap_merges_once_and_keeps_later_deadline and trigger boundaries](../../tests/test_incidents.py) and [retrospective window tests](../../tests/test_recording_analysis.py). For resource changes compare the [load harness](../../tests/diagnostics_load.py) with its [measurement notes](../../docs/reference/diagnostics-load.md).
