# GX transport evidence for #215

**Use one Hub and one observation-only Paho connection in the next prototype.**
Keep production writes disabled. The Hub alone loses SOC receipts and the MQTT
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

## Remaining production work

The lab provisions trusted certificates directly. First-contact confirmation,
pin storage, recovery after certificate changes and credential redaction
still need integration tests. The Hub exposes a connection flag and retries
automatically. The tests do not establish immediate loss notification or
fresh identity on every reconnect. Before enabling control, invalidate stale
data on either channel's loss, revalidate identity and capabilities, serialize
writes and check fresh matching reports within a deadline. Test disconnects
during dispatch and persisted cleanup separately. This proof covers a known
offline submission and a command with a matching readback on the simulated GX.
