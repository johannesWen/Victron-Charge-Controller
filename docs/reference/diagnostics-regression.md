# From a diagnostic recording to a regression test

Keep production archives private. Even a Support ZIP can reveal routines through timestamps, tariffs and power profiles. Use a short interval, leave comments out and review every field before sharing a description. Put only synthetic inputs and expectations in tests.

## Reduce the incident

1. In Diagnostics, select the event and extend the range back to the last known good state. Include the transition that established the protection state. Check coverage, gaps and missing context in the Support export. If the preceding state is unknown, record that uncertainty.
2. Follow the sequence numbers in `decisions.jsonl`. Check the decision's revision against `configuration.json` and the settings changes in `events.jsonl`. Compare the previous and current latches, calculation terms, desired action and target. A sample can miss several decisions.
3. Match `decision_id` and then `command_id` in `commands.jsonl`. Separate a request, a suppressed or sent command, its readback and the measured response. A matching readback alone cannot identify the writer or prove achieved power.
4. Describe the expected behavior from the control rule. Substitute synthetic sensors, power and SOC values, keeping the sequence, units and relevant threshold equalities. Remove unrelated inputs until a focused test still distinguishes the fault.

## Example with two visits to 20.1% SOC

A synthetic incident shows **Discharge** on both visits. With Force Discharge selected, Min SOC 20%, hysteresis 2 percentage points, 3,000 W Discharge Power and 1,500 W surplus, the [target](grid-setpoints.md) changes because the solar-only latch remembers the previous limit crossing.

| SOC in order | Solar only | Expected target | Reason |
| --- | --- | --- | --- |
| 20.1% from above 22% | No | −4,500 W | Battery and surplus both contribute |
| 20% | Yes | −1,500 W | Min SOC removes the battery contribution |
| 20.1% rising | Yes | −1,500 W | Still inside the hysteresis band |
| 22% | Yes | −1,500 W | Equality keeps the latch |
| 22.1% | No | −4,500 W | Full discharge can resume |

Run these tests from the repository root with Python 3.14, `requirements-dev.txt`, OpenSSL, Mosquitto 2.0 and `mosquitto_passwd` on PATH. The fixtures start disposable HA instances and a loopback GX. A skip means the simulator did not run.

```sh
python -m pytest -q tests/test_recorded_decisions.py::test_same_soc_retains_the_actual_latch_history
python -m pytest -q tests/test_gx_replay.py::test_solar_only_release_after_min_soc
```

The first test downloads a synthetic Support ZIP and compares its decision history with the authenticated HA view. The second recreates the two visits independently with recording off, then probes the release threshold. It drives SOC reports through `gx.control`, checks **Desired Action** and **Target Setpoint** and verifies the RAM sequence of −4,500, −1,500 and −4,500 W. Repeated targets need no immediate write.

For a sensitivity check, a disposable source copy allowed release **at** 22%. The second test failed with −4,500 W instead of −1,500 W. It passed with the original strict comparison. The fault was synthetic. For a real bug, keep the failing test, fix the cause and rerun the same case in CI. This workflow needs no archive import, generated tests or live GX access.

## Check control during recording

```sh
python -m pytest -qs tests/test_diagnostics_control.py
```

Each run uses the same four bursts of 75 equal HA reports. The test requests 6,500 W with a 5,000 W ceiling, measured import limiting and discharge hold enabled. Removing L2 makes grid power unavailable and pauses charging while the hold stays active. On recovery the simulator rejects two RAM writes. Each gets two verification reads. The watchdog latches Off, releases the hold and confirms Idle cleanup.

One run with Python 3.14.10, HA Core 2026.12.0, victron-mqtt 2026.11.6 and Mosquitto 2.0.21 produced identical broker traffic in all five modes. Each saw 26 read-topic publications including two keepalives, nine writes and 629 subscription filters including four from the simulator and test observer. The healthy recording lost no events. The stalled writer reported 295 dropped events.

| Diagnostics | Pause (ms) | Hold refresh (s) | RAM refresh (s) | Watchdog (s) |
| --- | ---: | ---: | ---: | ---: |
| Disabled | 16.8 | 5.089 | 5.067 | 2.020 |
| Buffering | 25.0 | 5.036 | 5.099 | 2.014 |
| Recording | 15.5 | 5.009 | 5.086 | 2.019 |
| Exporting | 18.5 | 5.092 | 5.068 | 2.019 |
| Writer pressure | 20.2 | 5.006 | 5.077 | 2.023 |

The test compares every read topic and count, ordered write targets, readback evidence and subscription filters against the disabled case. It allows independent reads to interleave. Timing comes from a monotonic loopback observer. Pause starts at the simulated phase-loss request. Watchdog time runs from the rejected RAM refresh to the first cleanup write. The export case holds a real authenticated ZIP download at a disk-space check. The pressure case stalls the recording writer at the same filesystem boundary and checks that HA reports event loss. These short runs exercise control during stalls. They cannot establish latency on a particular HA host, network or inverter.

Other scenarios run separately. `tests/test_gx_recording.py` covers silent writes, supersession, lost SOC and cleanup after reconnect. `tests/test_recorded_decisions.py` checks Max SOC at 95%, the 93% hysteresis boundary, pending confirmation below it, feedback timing and price loss. `tests/test_gx_replay.py` covers feed-in restrictions through a price outage. `tests/test_soc_recovery.py` and `tests/test_gx_stop_rehearsal.py` cover restored demand and guarded restart. Only the phase-loss and rejection scenario above runs in all five modes.
