# Diagnostics resource use

## One measured day

The run used Python 3.14.10, Home Assistant 2026.12.0 and Mosquitto 2.0.21
on a shared x86-64 Linux host with four vCPUs and 4 GiB RAM. Other test jobs ran
concurrently. Sizes use decimal MB. Peak resident memory covers the whole
pytest/HA process, including the simulator client, Python allocator and test
instrumentation. The broker runs separately.

| Metric | Disabled | Recording and ring |
| --- | ---: | ---: |
| Simulated day, wall seconds | 53.43 | 241.88 |
| Peak resident memory, MB | 218.62 | 329.67 |
| Event-loop delay, p95 / max ms | 17.20 / 191.36 | 8.49 / 257.24 |
| Force Charge to RAM write, p95 / max ms | 15.94 / 17.90 | 20.66 / 21.63 |
| Recorder storage, MB | 0 | 42.72 |

A separate thread schedules a callback about every 5 ms. Delay measures how
late that callback ran against the wall-clock deadline, including thread and
host scheduling. The 24 control probes per run measure from the HA mode request
to receipt of the 3,000 W RAM write by a loopback MQTT subscriber. The test
also waits for the GX observation and subsequent cleanup. These small samples
on a busy host cannot establish a latency guarantee or isolate recorder CPU cost.

All 24 requests reached the simulator in each run. With recording, the 95th
percentile for command delivery was 4.72 ms higher. The worst heartbeat delay
rose by 65.88 ms even though the 95th percentile fell. More wall time waiting
for disk during recording also gives the heartbeat more chances to run.

The recorder received 86,392 of 86,400 samples (99.991%). All
eight dropped samples and 361 dropped events fell within the four 20-second
windows around deliberate overloads. A high sample percentage can still hide
missing command evidence. Check both loss counters and the gaps around an
incident before drawing conclusions.

The full-day chart took **18.55 seconds**. The **17.10 MB Support ZIP** took
**57.22 seconds** to build and download locally. Its metadata reported four
gaps, 68 settings records, 713 decisions and 210 command records. The sample
and loss counts agreed with HA status. Through these two operations, process
peak memory reached 336.54 MB and heartbeat delay was 1.80 ms at the 95th
percentile, with a 15.09 ms maximum. Allow time for large investigations,
especially on slower hosts. Start with a short range around the incident and
include enough preceding context to explain the last decision. A range limits
the evidence shared, but the server may still scan the full recording. Wait for
one export to finish before starting another.

## Control during a full-day export

A second run added one Force Charge request after each simulated day.
The 3,000 W RAM write reached the loopback subscriber in **14.86 ms** with
diagnostics disabled and **26.16 ms** during Support ZIP generation. In both
cases HA observed the requested value. After the test selected Off, HA
reported cleanup complete with RAM back at zero.

The export probe started 5.01 seconds after the download request, once a
concurrent preview returned HTTP 429 (busy). Cleanup finished at 5.14 seconds.
The ZIP response headers arrived at 56.16 seconds and the 17.08 MB download
finished at 56.17 seconds. This check let the export proceed normally.
The [five-mode comparison](diagnostics-regression.md#check-control-during-recording)
separately tests a stalled disk.

These are single observations on a shared host. The disabled probe ran just
after the day ended. The export probe followed a full-day chart request with
the ring still active. The difference cannot establish the cost of exporting
or predict worst-case delay.

## Choosing limits

### 32 MB ring

The default 15-minute window delivered all 900 seconds and
used 8.44 MB at the first hour. With 60 minutes requested, one-minute status
checks from hour two onward showed 3,423–3,457 seconds (about 57 minutes) of usable
history. The highest reported ring usage was 31,999,991 bytes. Keep the 15-minute
default for this workload. Check actual history before relying on a long
pre-event window. More frequent changes shorten it. The ring budget covers
retained evidence and its accounting overhead. HA, queues, analysis and the
Python allocator need additional memory.

### 500 MB storage

The completed recording had 37.95 MB of compressed evidence.
The storage figure above includes the catalog and indexes. Seven days at
the measured growth rate would use roughly 299 MB, within the default limit.
This estimate excludes protected recordings and changes in activity. Allow
room outside the quota for database transactions, temporary exports and
other HA workloads. Writes
check for at least 128 MB free and export checks for 136 MB while building
the ZIP. Check storage growth and losses before starting a long run. A shorter
capture or slower measurement profile can reduce sample storage. A slower
profile still records events.

## Workload

The opt-in test in `tests/diagnostics_load.py` drives two separate Home Assistant
processes through the same synthetic day. Both use the isolated GX and a local
Mosquitto broker. One leaves recording and the ring off. The other starts a
24-hour High Detail recording with the 500 MB quota, enables the 15-minute ring
and requests 60 minutes after the first hour.

- The external grid meter reports every five seconds. Each minute boundary brings
  16 reports together. Four boundaries six hours apart carry 180 reports each
  to exercise overload. The meter reports unavailable for a minute every hour.
- Each hour includes a fixed plan edit, a burst of GX measurements and a Force
  Charge request at the five-minute mark, followed by Off and verified cleanup.
  Four one-minute GX SOC outages happen while Off.
- After completion an administrator opens the full-day chart over Home Assistant's
  WebSocket API and downloads the entire Support ZIP over authenticated HTTP.
  This measures server work and local delivery, excluding browser rendering.
  The test allows five minutes for this WebSocket response. Other tests retain
  their three-second timeout.
- The additional post-day probes are separate from the 24 hourly timings.
  The export probe waits five seconds for work to begin and requires the HTTP
  response to remain pending through cleanup. If a faster host finishes the
  export first, the test cannot confirm overlap and fails.

The test advances the HA event loop and UTC clock one second at a time, timestamps
meter reports accordingly and lets pending HA jobs finish every ten simulated
seconds. GX networking, disk writes and timing probes run at wall speed. The
recorder can group more samples per write than on a real host. A day spent mostly
Off also generates fewer commands than continuous control. Treat size and timing
as measurements of this workload only. Use a short recording on your host to
estimate typical growth before extending retention.

## Repeat the measurement

Use Linux with the Python 3.14 dependencies in `requirements-dev.txt`,
`mosquitto`, `mosquitto_passwd` and `openssl` on PATH. The test starts its own
loopback broker. Use separate processes so each peak resident memory reading
starts fresh. Run from the repository root with the test environment active.
Use a private, disk-backed temporary directory. Adjust the example path if
your home directory has limited space.

```bash
set -eu
export TMPDIR="$HOME/.cache/victron-load"
mkdir -p -m 700 "$TMPDIR"
run=$(mktemp -d "$TMPDIR/day.XXXXXX")
trap 'rm -r "$run"' EXIT
for mode in disabled recording
do
  python -m pytest -qs --basetemp="$run/$mode" tests/diagnostics_load.py -k "$mode"
done
```

Look for two passes and three JSON lines covering the disabled day, recording
day and investigation. This file runs only when requested explicitly. A skipped
test usually means the broker tools are missing.
