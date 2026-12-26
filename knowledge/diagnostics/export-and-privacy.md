# Export and privacy

Read this before exposing new fields, changing administrator access or sharing evidence. Even a filtered Support archive can reveal household routines through timestamps, tariffs and power profiles. Use a short interval, review its contents and use synthetic inputs for [regression tests](../../docs/reference/diagnostics-regression.md).

## Separate disclosure paths

[HA entry diagnostics](../../custom_components/victron_charge_control/diagnostics.py) combines build metadata, filtered GX identity, status and counters. It can report setup failure offline without opening another connection. Keep device-provided names, firmware suffixes and arbitrary exception text out of the report.

[Recording WebSocket commands](../../custom_components/victron_charge_control/websocket_api.py) require an active administrator. Details and chart points use [hide_private_note](../../custom_components/victron_charge_control/recording_chart.py) to indicate a note exists. The card sends and retrieves its text separately through [MarkerView](../../custom_components/victron_charge_control/marker_api.py) using authenticated HTTP. Reads return a sequence-to-note map with caching disabled. Keep text out of WebSocket frames, query parameters, entity attributes and error messages. The HA action's [marker validator](../../custom_components/victron_charge_control/recording.py) extracts the comment before service event dispatch and hides it in object representations.

## Trace a new measurement

1. Filter sensitive values **before capture**. For derived signals start at
   [Measurements._derived](../../custom_components/victron_charge_control/measurements.py).
   Paged [stored details](../../custom_components/victron_charge_control/recording_store.py)
   hide marker text in the WebSocket handler but bypass the export allowlist.
2. In [export_fields](../../custom_components/victron_charge_control/export_fields.py)
   check `READINGS`, `_FIELDS` for nesting and `_LABELS` for allowed strings
   including units. `READINGS` already includes every GX role from
   [metrics](../../custom_components/victron_charge_control/victron/metrics.py).
   Review what an added role exposes even when the export code is unchanged.
3. `Archive.measurements` writes sample rows to CSV with columns derived from
   `READINGS` and `READING`. Older samples can leave new columns blank.
   Check changes in `events.jsonl` as well. Plotting also requires reviewing
   [chart values](../../custom_components/victron_charge_control/recording_chart.py)
   and the [card chart](../../frontend/src/recording-chart.mjs).

## Export a stable window

[ExportView](../../custom_components/victron_charge_control/export_api.py) authorizes each POST to `/api/victron_charge_control/export` and rechecks access before returning data. It accepts completed sessions. Preview, report and download requests validate offset-aware times. The [card](../../frontend/src/recording-export.mjs) can send `expected_rows` so a follow-up that changed the session invalidates an earlier preview.

[Archive](../../custom_components/victron_charge_control/recording_export.py) clips the window and gaps, includes requested preceding context and follows earlier decision and settings references. Missing context is reported explicitly. Review `metadata.json` for sampling coverage, dropped events, units and direction signs before interpreting `measurements.csv` or the decision, command and event streams.

- Both Support and Personal exports of known formats use [export_fields.evidence and environment](../../custom_components/victron_charge_control/export_fields.py). Review nested field names and allowed string values when adding evidence. Validate stored rows again at export time, including old recordings.
- Marker comments are excluded by default. Explicit `include_notes` can add them to filtered evidence and the report. Treat comments as sensitive even if the remaining fields pass the allowlist.
- Unknown formats allow only the unfiltered Personal original. That request accepts only the action and session ID. It wraps one session's original summary and evidence blocks. Assume it may contain private data.

The export lock is separate from recording. A parallel request can receive HTTP 429. ZIP construction uses an anonymous temporary file in the recording directory and streams it with caching disabled. Preserve cleanup on disconnect and failure. Narrowing a window can still require scanning the recording.

## Verification

Review [test_every_request_requires_an_active_administrator, outdated previews, filtered ZIPs and unknown formats](../../tests/test_recording_export.py), [test_card_notes_stay_out_of_logs_and_websocket_frames](../../tests/test_recent_history.py), [test_device_strings_and_log_records_are_private](../../tests/test_gx_diagnostics.py) and [card download handling](../../frontend/test/overview-card.test.mjs). Include injected private strings and failed requests in regression cases.
