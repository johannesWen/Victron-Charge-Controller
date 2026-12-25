# GX transport evidence for #215

The prototype uses one Hub and one observation-only Paho connection.
The Hub alone loses SOC receipts and the MQTT
protocol supplies no command identifier to distinguish a read response from a
delayed write report.

Follow the [native setup](README.md#run-the-protocol-tests) and run the test suite
from the repository root.

```sh
python -m pytest -q dev/gx/tests
```

The [protocol tests](tests/test_protocol.py) use Python 3.14, victron-mqtt
2026.11.6, Paho 2.1.0 and a disposable loopback installation. The excerpts
below came from Mosquitto 2.0.21. The tests inspect broker ingress and the
public clients' received values. The IDs and credentials are synthetic.

## What reached the clients

After wildcard Serial discovery and the Hub's first full publish, we replayed
one SOC sequence on the same connection. Even with
`update_frequency_seconds=0`, `Metric.on_update` reported only three samples.

| SOC notification in receipt order | Hub callback | Reader |
| --- | --- | --- |
| 61 | 61 | 61 |
| 61 again | absent | 61 |
| 0 | 0 | 0 |
| Malformed JSON | absent | parse error |
| Zero bytes | absent | endpoint removed |
| 63 | 63 | 63 |

A targeted read of an inactive RAM setpoint separately yielded
`{"value": null}`. The reader uses a distinct client ID, checks the same
installation's Serial, subscribes only to its `N` tree and sends empty `R`
requests. The public Hub API lacks an equivalent targeted read. Only the Hub
sends keepalives and calls `WritableMetric.set()`.

## Commands and replies

Each row shows a broker-observed command, the subsequent notification and
the response to a separate targeted read. Both returned the indicated value.

| Target | Command | Notification | Read |
| --- | ---: | ---: | ---: |
| Permanent Idle | 80 W | 80 | 80 |
| RAM grid target | −500 W | −500 | −500 |
| Max feed-in | 0 W | 0 | 0 |
| RAM max discharge | 0 W | 0 | 0 |
| DC PV feed-in | ON | 1 | 1 |

Selected broker lines from one run show QoS 0 and retain flag 0.

```text
Received PUBLISH from victron_mqtt-4qgs3YqX-0 (d0, q0, r0, m0, 'W/aabbccddeeff/settings/0/Settings/CGwacs/AcPowerSetPoint', ... (13 bytes))
Received PUBLISH from victron_mqtt-4qgs3YqX-0 (d0, q0, r0, m0, 'W/aabbccddeeff/hub4/0/Overrides/Setpoint', ... (15 bytes))
Received PUBLISH from gx-emulator (d0, q0, r0, m0, 'N/aabbccddeeff/hub4/0/Overrides/Setpoint', ... (15 bytes))
Received PUBLISH from vcc-reader (d0, q0, r0, m0, 'R/aabbccddeeff/hub4/0/Overrides/Setpoint', ... (0 bytes))
Received PUBLISH from gx-emulator (d0, q0, r0, m0, 'N/aabbccddeeff/hub4/0/Overrides/Setpoint', ... (15 bytes))
Received PUBLISH from victron_mqtt-4qgs3YqX-0 (d0, q0, r0, m0, 'W/aabbccddeeff/settings/0/Settings/CGwacs/MaxFeedInPower', ... (12 bytes))
Received PUBLISH from victron_mqtt-4qgs3YqX-0 (d0, q0, r0, m0, 'W/aabbccddeeff/hub4/0/Overrides/MaxDischargePower', ... (12 bytes))
Received PUBLISH from victron_mqtt-4qgs3YqX-0 (d0, q0, r0, m0, 'W/aabbccddeeff/settings/0/Settings/CGwacs/OvervoltageFeedIn', ... (12 bytes))
```

While a 250 W command was delayed by 600 ms, the broker accepted a later
read. The reader saw the old null first and 250 second. A rejected 300 W
command returned 250. A 350 W attempt and read both went unanswered for the
800 ms test window. Restoring replies yielded 250. In another run a GX
restart cancelled a delayed command, cleared both RAM overrides and retained
the 80 W Idle setting.

## Disconnects and trust

We forced one channel off at a time with a short-lived duplicate-ID login.
The Hub still received SOC 78 while the reader was absent. A fresh reader
checked Serial and read back 78. When the Hub disconnected, the reader still
saw 120 W. An offline 990 W call raised `NotConnectedError`. After a GX
restart and automatic Hub reconnect, the new full publish and targeted read
both showed null. The broker counted **one** write across this entire run.

```text
Received PUBLISH from victron_mqtt-fqnDBBVG-0 (d0, q0, r0, m0, 'W/aabbccddeeff/hub4/0/Overrides/Setpoint', ... (14 bytes))
Client victron_mqtt-fqnDBBVG-0 already connected, closing old connection.
Client victron_mqtt-fqnDBBVG-0 disconnected.
Received PUBLISH from vcc-reader (d0, q0, r0, m0, 'R/aabbccddeeff/hub4/0/Overrides/Setpoint', ... (0 bytes))
Received PUBLISH from victron_mqtt-fqnDBBVG-0 (d0, q0, r0, m0, 'R/aabbccddeeff/keepalive', ... (87 bytes))
Received PUBLISH from vcc-reader (d0, q0, r0, m0, 'R/aabbccddeeff/hub4/0/Overrides/Setpoint', ... (0 bytes))
Client vcc-reader disconnected.
Client victron_mqtt-fqnDBBVG-0 disconnected.
```

The first disconnect is the temporary login closing. The last two are the
reader and Hub shutting down. Both clients reported disconnected and the
broker observed their departures before teardown.

The [lab tests](tests/test_lab.py) verify HTTPS pairing and MQTT independently
on the real sockets. A replacement HTTPS certificate produced zero pairing
requests. A replaced broker certificate failed before login. Rotating the
broker certificate in place also blocked automatic Hub reconnect and a new
reader connection. Both used the original MQTT trust context.

## Command verification for #218

The [command tests](tests/test_commands.py) exercise the GX client against the
same loopback broker. All five writes above came from the Hub with retain off.
Only a fresh observation of the bound target on the synchronized reader can
confirm a request. The reader uses MQTT 5 with `retainAsPublished`. With
MQTT 3, Mosquitto cleared the flag on a retained 180 W publication sent to
an existing subscriber and the test falsely confirmed RAM.

For two 100 W permanent setpoint requests, the simulator started at 50 W.
The table shows elapsed seconds from dispatch to observing each broker log
entry and the final outcome, sampled every 10 ms in one run.

| Fault | Hub write | First read | Second read | Outcome |
| --- | ---: | ---: | ---: | --- |
| Reject | 0.011 | 0.520 | 1.512 | Mismatch at 2.012 s, still 50 W |
| Timeout | 0.011 | 0.519 | 1.520 | Timeout at 2.017 s, no reply |

The checks share the five-second refresh schedule. Tests move a periodic read
to 0.2, 1.0 and 1.8 seconds into a silent command window and count two reads
in each case. A delayed echo from a superseded request needs another observation
after a new read. A match cannot identify the writer, prove renewal of an
unchanged override or establish actual power at the battery or grid.

### Home Assistant stop and release

The [broker cycle test](../../tests/test_gx_actions.py) recorded these writes
on the loopback simulator and checked the same topics in Mosquitto's log.
The test supplies a 6,500 W request with Disable Discharge through the
controller's planner input. The Home Assistant mode action only offers
Manual Idle and Off.

| Stage | Observed writes |
| --- | --- |
| Permanent Idle | One correction from 50 W to 0 W. The delayed 0 W report arrived before active RAM. |
| First command and five-second refresh | Two 5,000 W RAM requests and two 0 W discharge holds. The configured upper bound was 5,000 W. |
| Observer disconnected, Dynamic ESS enabled, reconnect and entry reload | None. The stop and release obligation survived. Automated Auto and Manual selections failed. |
| Dynamic ESS cleared | One 0 W RAM reset and one −1 discharge release. |
| Clean Off for 5.3 seconds, then explicit release in integration options | None. Release left control Off. |
| Separate Manual selection | One 0 W RAM request. |

The trace ends before test teardown. Neither the 5,000 W request nor the
hold replayed after reconnect. The run exercises simulated MQTT reports
and cannot establish battery power or physical export behavior.

### Control boundary tests

The [controller tests](../../tests/test_gx_control.py) use a simulated
clock and ordered GX reports. They check that permanent Idle corrections
survive Off and restart even before the first RAM write. When a correction
is still pending at restart, the controller waits a full minute before
retrying a verified difference. The feed-in cap applies to negative Idle
in permanent storage and RAM, including cleanup. An unknown or unverified
limit clamps export to zero and prevents enabling DC PV feed-in.

An unchanged RAM refresh retains the last confirmed target for takeover
detection. A deviation pauses writes pending a fresh read, even across a
stop or restart. Repeated deviation raises a Repair. Invalid evidence
cannot authorize cleanup. The Home Assistant tests also open two release
forms and verify that an old form cannot clear a later stop with the same
reason.

## Controller replay for #219

The [controller replay](../../tests/test_gx_replay.py) uses Home Assistant
2026.12.0, Python 3.14 and the isolated Mosquitto lab. With the native
[protocol prerequisites](README.md#run-the-protocol-tests) and
`requirements-dev.txt` installed, run the following from the repository root.

```sh
python -m pytest -q tests/test_gx_replay.py
```

For the v2.5.0 reference at `dc29262`, the Home Assistant fixture from
`tests/test_tariffs.py` supplied simulated meter and Victron entities.
After each action we refreshed the coordinator and recorded the desired
action, RAM number service values, discharge override and History sensors.
The native replay drove HA selectors, switches and schedule actions and
recorded Hub writes with a separate subscriber. These are simulated
commands and observations. No live hardware was involved.

The table shows RAM watts in order, omitting identical refreshes and Off
cleanup. The native run started with permanent Idle at 50 W. On activation
the Hub corrected it to 0 W once in each scenario.

| Input or HA action | v2.5.0 | Native GX replay |
| --- | --- | --- |
| Off, 8 ct/kWh, buy formula `price + 10`, sell formula `price / 2`. Import 100 → 101 kWh, export 20 → 21 kWh | €0.18 cost, €0.04 revenue, 1 kWh each way. Initial RAM 0 W. | Same totals. Zero writes through setup, meter changes and plan edits. |
| Force Charge at 65% with Disable Discharge, reach 95% Max SOC, then Off | 3,000 → 0. Hold at 0 W until Off released it with −1. | 3,000 → 0. The Hub refreshed the hold at 0 W during the pause and released it with −1 on Off. |
| Force Discharge with 1,000 W solar surplus, 65% → 10% Min SOC → 8% | −4,000 → −1,000 → 0 | −4,000 → −1,000 → 0 |
| Manual charge slot, disable and restore charge permission | 3,000 → 0 → 3,000 | 3,000 → 0 → 3,000. Hold stayed at 0 W. |
| Change to PV Charge, then Discharge, enable a 1,500 W Grid Consumer | 0 → −4,000 → −3,500 | 0 → −4,000 → −3,500. PV Charge released the hold with −1. The load adjustment took five seconds. |
| Select fixed plan 1 with a charge slot, then Auto | 3,000 with hold at 0 W | 3,000 with hold at 0 W |
| Force Charge with measured import limiting, then settled battery 2,500 W and grid 3,300 W, then grid loss | 3,000 → 3,800 → 0 | 3,000 → 3,800 → 0. Removing L2 paused charging with the other phases and separate meter still online. |

In one native feedback run the Hub refreshed RAM and the discharge hold
5.01 seconds after initial dispatch. The 3,800 W correction followed
0.13 seconds later. The unchanged refresh left the feedback settling
period intact.

### Effective export price loss

With import still priced at 8 ct/kWh, the separate export price went from
5 to −1 ct/kWh, then unavailable, then back to 5. In Force Discharge,
the broker recorded a change from 5,000 W max feed-in, DC PV enabled
and −3,000 W RAM to 400 W max feed-in, DC PV disabled and −400 W RAM.
HA showed **Price unavailable** during the outage. The only write during
that interval was the −400 W RAM refresh. Once the price returned with
control still active, the Hub restored the 5,000 W limit, enabled DC PV
and resumed −3,000 W RAM.
