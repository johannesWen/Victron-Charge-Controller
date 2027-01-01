# Isolated GX simulation

Read this when a change depends on pairing, MQTT traffic, reconnects or device
responses. Use only disposable HA instances, credentials and loopback devices.
Keep live battery and grid equipment out of every test.

## Choose a run

| Question | Run |
| --- | --- |
| What did the MQTT client and GX exchange? | From [dev/gx](../../dev/gx/README.md) run `docker compose --profile test run --rm --build tests`. The [test service](../../dev/gx/compose.yaml) has only loopback networking at runtime. |
| How does HA react to the same traffic? | From the root with [integration dependencies](../../requirements-dev.txt) run `python -m pytest -q -rs tests/test_gx_actions.py tests/test_gx_replay.py`. |
| How can I inspect a fault interactively? | Follow the [private dashboard instructions](../../dev/gx/README.md#open-the-dashboard) or the [upgrade rehearsal](../../dev/gx/rehearsal.md). Verify the separate HTTPS and MQTT fingerprints. Tear down the profile after use. |

For a native protocol run use a separate Python 3.14 environment with
[lab dependencies](../../dev/gx/requirements.txt) and run
`python -m pytest dev/gx/tests` from the root. The [suite fixture](../../dev/gx/tests/conftest.py)
imports the transport without HA. Native broker runs need OpenSSL,
Mosquitto 2.0 and `mosquitto_passwd` on PATH as an unprivileged user.
The [HA gx fixture](../../tests/test_gx_flow.py) skips when either Mosquitto
executable is missing. Starting the dashboard cannot satisfy this check.

## Select the evidence

- [Lab tests](../../dev/gx/tests/test_lab.py) cover directed discovery,
  pairing and certificate replacement. Pair with [HA trust](../../tests/test_gx_trust.py)
  and [flow tests](../../tests/test_gx_flow.py) for user confirmation and reauthentication.
- [Protocol tests](../../dev/gx/tests/test_protocol.py) compare public Hub
  behavior with raw reports. [Session tests](../../dev/gx/tests/test_session.py)
  exercise [GXClient](../../custom_components/victron_charge_control/victron/client.py)
  through retained reports, channel loss, new snapshots and guard refreshes.
- [Command tests](../../dev/gx/tests/test_commands.py) exercise
  [Commands.send and tick](../../custom_components/victron_charge_control/victron/commands.py).
  Check the bound instance, effective value, verification reads and deadline.
  Include a late echo after supersession or session loss.

## Inject a fault

Use [simulator](../../dev/gx/lab.py) with ephemeral ports. Pass initial
`reports` or `omit` through indirect parametrization of `gx`. Then use
`await gx.control(...)` to change the [emulator](../../dev/gx/emulator.py).
Try `lost_soc=True` or `phase_loss=True` for one missing input.
Silencing GX leaves MQTT connected. `mqtt_outage=True` disconnects both
channels. `restart=True` resets RAM overrides. Exercise delayed, rejected
and silent writes separately. Both silence of the whole GX and a broker
outage cancel pending delayed writes, so test a late echo before either fault.

### Reproduce a phase mismatch

In [the session tests](../../dev/gx/tests/test_session.py),
`test_grid_only_uses_all_confirmed_fresh_phases_and_preserves_receipt_age`
keeps a three-phase binding. A partial L1 update leaves the sum dated at
the oldest contributing phase. With the count and L1 still fresh, L2 and
L3 remain usable at 120 seconds and expire just beyond it.

Use `await lab.control(phase_count=1)` to change the advertised count while
L2 is missing. A single injected notification can be overwritten by the
next routine read. The simulator keeps the count independent of its three
power reports so the mismatch survives that read. After restoring L2,
wait for the count and all three readings, then check again after a
refresh. Three −40 W readings and a separate −120 W meter still leave the
bound sum unavailable. Restore `phase_count=3` with fresh power reports
and verify the sum and receipt time. The [emulator test](../../dev/gx/tests/test_emulator.py)
`test_controls_validate_a_batch_before_applying_it` checks that this fault
leaves the dashboard state unchanged and an invalid count rejects the whole batch.

### Resume a held plan read

A full simulator refresh can deliver SOC before the last ESS guard. In
[HA SOC replay](../../tests/test_gx_soc_replay.py), `wait_for_restore_readings`
waits for the expected SOC, no guard conflicts and all required readings
before releasing the plan. Waiting for SOC alone can trip the watchdog when
the other readings are still stale. The plan itself can still block dispatch.

## Verification

Subscribe before HA setup using `record_gx` from
[replay tests](../../tests/test_gx_replay.py). Use `record_writes` or its
`writes` fixture for commands alone. Use `traffic` from
[protocol tests](../../dev/gx/tests/test_protocol.py) to count broker ingress
once. Inspect read requests (`R/`), writes (`W/`) and reports (`N/`)
separately. Wait for bounded observable conditions and check for extra writes
as well as the expected target. [HA actions](../../tests/test_gx_actions.py)
exercise stop, cleanup and deliberate release. A matching readback cannot
establish who wrote the setting or how much power flowed. See the
[transport evidence](../../dev/gx/evidence.md) for simulator limits.
