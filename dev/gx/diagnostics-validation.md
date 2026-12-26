# Diagnostics release checks for #252

The 13 checks follow [#242](https://github.com/johannesWen/Victron-Charge-Controller/issues/242).
The integration and card came from `63a60d3`. Tests used synthetic data,
Home Assistant Core 2026.12.0, Python 3.14.10 and disposable loopback GX
installations with Mosquitto 2.0.21. No live battery, grid or production archive
was involved.

## Evidence

Test filenames below are relative to [tests/](../../tests/). The
[five-mode comparison](../../docs/reference/diagnostics-regression.md#check-control-during-recording)
uses a single repeatable fault sequence. Additional boundary cases run separately.

| # | Check | Result and evidence |
| --- | --- | --- |
| 1 | Installation and upgrade | A fresh HA setup flow and a 1.2 entry upgrade left the timer idle, ring and automatic recording off, storage at zero and all eight entities disabled. Explicit choices survived another upgrade. Standard HA diagnostics returned SOC during recording. See `test_recording_entities.py`, `test_recording_export.py` and `test_gx_migration.py`. |
| 2 | Control equivalence | Disabled, buffering, recording, a stalled export and stalled writing produced the same actions, 26 read publications, nine ordered writes and 629 subscription filters. The 5,000 W ceiling, discharge hold, pause, refresh, failed verification, watchdog and cleanup matched. See `test_diagnostics_control.py` for timing bounds. |
| 3 | Protection | At 20.1% SOC, descending from above the release threshold gave −4,500 W. Rising from Min SOC gave −1,500 W. `test_recorded_decisions.py`, `test_gx_replay.py` and `test_gx_recording.py` cover SOC equality, hysteresis, feedback, missing phases, price loss, export limits and Idle/RAM confirmation. See also `test_soc_recovery.py`, `test_grid_import_limit.py` and `test_gx_stop_rehearsal.py` for recovery, stale inputs and restored schedules. |
| 4 | Time and order | All three intervals, repeated equal reports, supersession, rapid confirmations, revisions and zero versus inactive or missing values remained distinguishable. A minute spanning Berlin midnight and a minute in the repeated hour each clipped a restart gap to 12 missed Standard samples. See `test_recording.py`, `test_measurements.py`, `test_gx_recording.py` and `test_recording_export.py`. |
| 5 | Capture lifecycle | Timed and early stops, duplicate starts, markers, empty and truncated history, trigger selection, pre/post bounds, manual overlap, fault grouping and distinct faults followed the configured deadlines. Repeats shared one notification. Off and ordinary SOC cutoffs alone stayed quiet. See `test_recording.py`, `test_recent_history.py` and `test_incidents.py`. |
| 6 | Recovery | Reload before and after the deadline, lost GX contact, guarded reconnect, damaged blocks and automatic interruptions preserved available evidence. Restoring a filesystem snapshot taken during finalization yielded a partial archive with the original SOC, unknown loss and no GX write. Reload preserved the stop and schedule. See `test_recording_storage.py`, `test_recording_export.py`, `test_incidents.py` and `test_gx_recording.py`. |
| 7 | Storage and isolation | Time and memory eviction shortened history. Age, count and size cleanup spared active and protected data. Low space, failed writes and refused downloads left committed data readable after recovery. Stalled disk checks allowed HA and control to proceed while losses became visible. See `test_recent_history.py`, `test_recording_storage.py`, `test_recording.py` and `test_recording_export.py`. |
| 8 | Simulated day | The [separate load run](../../docs/reference/diagnostics-load.md) fit a day in 42.72 MB of the 500 MB quota. The 32 MB ring covered 15 minutes but only about 57 of 60 requested minutes. Four deliberate overloads cost eight samples and 361 events. The 95th percentile command delay rose by 4.72 ms. See `diagnostics_load.py` for the accelerated clock, bursts, outages, revisions, chart and ZIP checks. |
| 9 | Access | HA automation contexts used all five actions. Active administrators shared settings and a single session. Direct service, WebSocket and HTTP checks rejected unauthorized access, including management and a valid range download with notes. See `test_recording.py`, `test_recent_history.py`, `test_recording_entities.py`, `test_recording_storage.py`, `test_recording_chart.py` and `test_recording_export.py`. |
| 10 | Export | `test_recording_export.py` opened all eight members, parsed CSV, JSON and JSONL, matched commands to decisions and settings, checked signs, units, coverage, bounds and earlier context, and read unversioned data. An unsupported version allowed only the unfiltered Personal original. In a separate fresh capture stopped immediately, preview, ZIP metadata and report all flagged the missing preceding decision. |
| 11 | Privacy | Both ZIP variants and standard HA diagnostics excluded seeded private data. Notes required explicit export consent. Ranges excluded unrelated notes, copied reports matched Markdown, and filenames, notifications and card replies stayed filtered. See `test_recording_export.py`, `test_recent_history.py`, `test_recording_storage.py` and the browser observations below. |
| 12 | Analysis and UI | `test_recording_analysis.py` and `test_recording_chart.py` checked rule thresholds, severity, decision links, missing evidence and large traces. Card tests covered the fifth view, Settings default, duration and triggers, late replies and access changes. The two-client rehearsal below observed no control writes during inspection. |
| 13 | Regression and guidance | The [operator guide](../../docs/operating-guides/investigate-an-incident.md) leads to a [minimal simulated regression](../../docs/reference/diagnostics-regression.md) that detected a deliberately wrong release at exactly 22% SOC. The tracked card rebuilt identically. Check the PR’s [tests / tests job](../../.github/workflows/tests.yml) for the full Python run and exact coverage comparison. |

A [repeat of the day simulation](../../docs/reference/diagnostics-load.md#control-during-a-full-day-export)
checked active export separately from the stalled disk in check 2. One
post-day Force Charge command reached the loopback observer in 14.86 ms with
diagnostics disabled and 26.16 ms during full-day Support ZIP generation.
A concurrent preview returned HTTP 429. HA observed 3,000 W. After the test
selected Off, HA reported cleanup complete with RAM back at zero at 5.14 s,
well before the ZIP response headers arrived at 56.16 s.
These two observations cannot isolate export overhead or establish a
latency bound.

## Repeat the checks

Use the [HA test environment](../README.md#test-v3-with-a-simulated-gx) and
Node 20 from the repository root. Check for skipped broker tests. Run the
[separate day simulation](../../docs/reference/diagnostics-load.md#repeat-the-measurement)
in addition to the normal suite.

```sh
python -m pytest --cov=custom_components --cov-report=xml --cov-report=term
(cd frontend && npm ci && npm test && npm run build)
git diff --exit-code HEAD -- custom_components/victron_charge_control/static/victron-charge-controller-card.js
```

## Card and browser observations

Node 20.20.2 and npm 10.9.11 passed 379 tests with no skips. Source review
covered the editor, polling, point selection, authenticated export and Lit text
handling. The rebuilt card matched all 261,104 tracked bytes, SHA-256
`29a9d6f4ae643d36688000ee610a6d16bd0a1462b7e47e366119aeac0fa8a342`.

Serve the repository on loopback with `python -m http.server --bind 127.0.0.1`
and open the three `*.browser.html` fixtures under [frontend/test/](../../frontend/test/).
Chromium 161.0.8219.4 passed the chart, plan and drag checks at 1366×900 and
360×800 with touch emulation. The chart used synthetic replies with 234,567
rows in the catalog and 720 plotted points. Cursor alignment, gap breaks and
missing decision and command notices were visible at narrow and wide card widths.

A separate one-off rehearsal bridged two Chromium contexts to the same HA
fixture's WebSocket dispatcher and authenticated marker and export endpoints.
Mobile enabled automatic capture, the required ring and oscillation detection.
Desktop started a 15-minute session. Mobile marked and stopped it. Three Min SOC
entries produced one observation linked to the −1,500 W solar-only target.
Both clients selected the chart, previewed a range, copied a report and
downloaded matching Support members. Marker markup rendered as text and the
note stayed out of both exports. Protection, canceled deletion, disconnect and
ready events, confirmed deletion and catalog updates worked across the two cards.
Inactive and non-admin views made no recording requests. During review with
control Off, periodic GX reads continued without writes or external requests.

The browser rehearsal used simulated connection events and a bridge outside
the committed fixtures. It does not cover the full Lovelace login flow,
physical phones, other browser engines or a real network reconnection. File
faults and entry reloads simulate interruption. The timing and loss measurements
apply to the tested workloads and host.
