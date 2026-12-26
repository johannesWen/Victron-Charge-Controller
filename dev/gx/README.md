# Disposable GX simulator

Run from `dev/gx/` with Docker Compose. The lab starts its own Mosquitto
broker and simulated Venus OS 3.85 device. It uses no Home Assistant
configuration and accepts no real device addresses or credentials.

To exercise Home Assistant, follow the [v3 release rehearsal](rehearsal.md).
See the [diagnostics release checks](diagnostics-validation.md) for recording, export and card validation.
The tests start their own loopback GX, independent of the dashboard.

## Open the dashboard

```sh
docker compose --profile gx up --build
```

Open [the dashboard](https://127.0.0.1:8443/) and compare the browser's
SHA-256 certificate fingerprint with the **HTTPS** fingerprint in the terminal
before accepting the self-signed certificate for this session. Each start
generates a new password and two separate one-day certificates. Restart
the lab if either expires. Press Ctrl+C and run `docker compose --profile gx down`
to remove the container and its network.

Publish battery SOC and power, grid power, PV and Dynamic ESS. Try a missing
SOC signal or phase L2, then restore it. Clear **GX online** to silence
the GX while keeping MQTT connections open. Check **MQTT outage** to
stop Mosquitto and disconnect all clients. The dashboard stays available.
Clear the outage to restart the broker with the same port, credentials and
certificate. Both faults cancel pending delayed writes. **Restart GX** resets
RAM overrides. Select **Delay**, **Reject** or **Timeout** to change the
response to a write.

The interactive profile has a dedicated Docker bridge and publishes only on
host loopback. Keep the ports private. Local processes can change simulation
state and request the same disposable credentials throughout the session.

| Endpoint on 127.0.0.1 | Purpose |
| --- | --- |
| TCP 8443 | HTTPS dashboard, device description and token pairing |
| TCP 8883 | Authenticated MQTT over TLS with its own **MQTT** fingerprint |
| UDP 1901 | Directed SSDP search for the GX description, without LAN multicast |

## Run the protocol tests

See the [transport evidence](evidence.md) for broker traces, client behavior
and limitations for production control.

```sh
docker compose --profile test run --rm --build tests
```

CI runs this command. After the image build, the test container has only
loopback networking. Each test starts a fresh lab on ephemeral ports, even
if the interactive profile is already running.

For a native run, use Python 3.14 as an unprivileged user with OpenSSL,
Mosquitto 2.0 and `mosquitto_passwd` on PATH. From the repository root in
a separate virtual environment, run the following commands.

```sh
python -m pip install -r dev/gx/requirements.txt
python -m pytest dev/gx/tests
```

The tests supply explicit trust to the HTTPS pairing session and MQTT
clients. They observe certificate rejection at the pairing handler and
in Mosquitto's trace, including a broker certificate reload on the same
port. These results cover the simulator only.

## Refresh and command verification

The GX session tests check the reader's five-second requests for required
endpoints, conflict checks, selected grid power and available battery power.
The reader probes both extra runtime guards on every connection and keeps
refreshing each guard the installation has offered. It requests other observed
optional readings after 60 seconds, halfway to their freshness limit.

The observer requires MQTT 5 to distinguish live retained publications from
fresh reports. The Hub remains the only writer. During a command's two-second
window, the reader makes up to two checks of the bound target. A periodic
read after dispatch counts toward that budget. See the [command traces](evidence.md#command-verification-for-218)
for rejection, silence and the limits of matching readback.
