# Diagnostic architecture

Read this when adding an observation or tracing a mismatch between the live controller, a recording and an incident report. The integration has a [current HA diagnostic snapshot](../../custom_components/victron_charge_control/diagnostics.py) and a separate, optional history of events. The dashboard's History view uses [HA Recorder statistics](../frontend/backend-interfaces.md) independently of both.

## Evidence flow

```mermaid
flowchart TD
    HA[HA states and cached forecasts] --> M[Measurements]
    GX[GX reports and command transitions] --> M
    GX --> T[GXTrace]
    C[Controller planning and dispatch] --> D[DecisionRecorder]
    M --> R[Entry recorder]
    T --> R
    D --> R
    R --> H[Volatile ring]
    R --> I[IncidentRules]
    I -->|Trigger or group| W[Capture writer]
    H -->|Save or prepend history| W
    R -->|Timed recording| W
    W --> S[(RecordingStore)]
    S --> P[Paged details]
    S --> A[Filtered archive rows]
    A --> B[Chart and point lookup]
    A --> F[Findings and export]
```

[Recorder._attach](../../custom_components/victron_charge_control/recording.py) shares the source across a timed session, the ring and armed rules. Its consumers observe existing reports and decisions. Adding a reader must preserve broker traffic, watchdog timing and the ability to control the system while storage stalls.

## Trace one observation

1. [Measurements](../../custom_components/victron_charge_control/measurements.py) samples the selected inputs and records changes between samples. Preserve source, unit, quality, receipt time and age. Real zero, absent data and a stale reading have distinct meanings.
2. [DecisionRecorder](../../custom_components/victron_charge_control/recorded_decisions.py) captures the actual settings revision, planning inputs, latch transitions, target calculation and dispatch. A later SOC or price sample cannot reconstruct the history that produced a decision.
3. [GXTrace](../../custom_components/victron_charge_control/gx_trace.py) records safety and command transitions. Follow `decision_id` and then `command_id` across intervening decisions. A confirmed setting alone cannot establish the measured response.
4. [RecordingStore.page](../../custom_components/victron_charge_control/recording_store.py) resolves earlier context across page boundaries. [Recording charts](../../custom_components/victron_charge_control/recording_chart.py) preserve endpoints, extrema and outages in bounded buckets. Use the point request to recover the original sequence, settings and linked transitions. Respect command truncation and gaps before inferring a cause.

For a new field, check the [capture rules](recording.md), [storage compatibility](storage-and-recovery.md), [export allowlist](export-and-privacy.md) and [card presentation](../../frontend/src/diagnostics.mjs) together. The [incident guide](../../docs/operating-guides/investigate-an-incident.md) gives the operator's investigation sequence.

## Verification

Start with [test_control_traffic](../../tests/test_diagnostics_control.py) to compare disabled, buffering, recording, exporting and stalled operation. Use [measurement outages](../../tests/test_measurements.py), [test_same_soc_retains_the_actual_latch_history](../../tests/test_recorded_decisions.py) and [test_point_resolves_command_and_its_original_decision_context](../../tests/test_recording_chart.py) for the individual boundaries. The [regression guide](../../docs/reference/diagnostics-regression.md) shows how to reduce an incident to synthetic inputs.
