# GX transport and measurement freshness

Read this when changing connection setup, MQTT subscriptions, binding or how a measurement becomes usable. The controller connects directly to one local GX. Its own HA sensor entities mirror evidence. Disabling or renaming a mirror must leave control unchanged.

## Session boundary

[GXClient and _Session](../../custom_components/victron_charge_control/victron/client.py) pair two connections. The public `victron_mqtt.Hub` supplies writable metrics. A separate Paho MQTT v5 observer receives raw notifications and publishes targeted read requests. This preserves identical reports, explicit nulls and invalidations that a changed-value cache could lose.

1. [Trust checks](../../custom_components/victron_charge_control/victron/trust.py) verify HTTPS pairing and MQTT separately. System trust or a confirmed leaf fingerprint is checked before credentials are sent. Plaintext requires an explicit selection without credentials. Keep secrets and raw payloads out of diagnostics and exceptions.
2. The observer checks `system/0/Serial` against the topic installation and any saved ID. Only the serial may be retained. After subscription acknowledgement it requests the optional runtime guards before Hub starts the full publish.
3. Both Hub's first refresh and the observer's `full_publish_completed` must arrive. Firmware checks require Venus OS 3.50 or higher and 3.80 or higher for pairing. Only then are queued reports forwarded in order. [Setup](../../docs/getting-started/setup.md) also requires reviewing capabilities and service instances.
4. Either channel dropping invalidates the session. A gap of at least one second between `_Session.ready` checks also invalidates it because Hub could have reconnected while HA was busy. `_supervise` opens a new generation with fresh observations. Connection retries back off from one to sixty seconds. Authentication or trust failures during reconnect trigger reauthentication.

Before forwarding individual reports, `_Session._connect` passes the validated queue to `GXRuntime._replay`. An attached [coordinator](coordinator.md) processes the SOC and selected minimum in receipt order before any callback can dispatch from the final snapshot. Historical observations update protection. Dispatch still requires fresh evidence from the current session. [HA replay](../../tests/test_gx_soc_replay.py) covers the resulting decisions and MQTT writes.

## Reading a report

[ROLES and Reports](../../custom_components/victron_charge_control/victron/metrics.py) map exact paths to the selected settings, Hub4 or meter instance, or fixed system paths. `Reports.record` advances monotonic `received_at` on identical samples while retaining `changed_at`. An empty payload means removed, malformed JSON means malformed, and a null override means inactive only for RAM and hold. An inactive override cannot confirm a numeric write.

`Reports.read` returns stale values as unavailable after 15 seconds for required roles and guards, or 120 seconds for optional roles. The age boundary itself is inclusive. A three-phase sum requires the configured phase count and all three valid phases. Its receipt time is the oldest contributor. A missing phase cannot trigger a switch to an unrelated meter.

`_Session.refresh` normally requests critical paths every five seconds and shares recent reads with verification. `Reports.refresh_paths` limits requests to bound sources and defers many optional readings until 60 seconds old. [GXRuntime._report](../../custom_components/victron_charge_control/victron/runtime.py) remembers support for the acquired and scheduled guards across reloads. Each session still needs current values for supported paths.

## Verification

- [Session tests](../../dev/gx/tests/test_session.py) cover `test_hub_reconnect_during_busy_loop_discards_old_reports` and `test_ordered_observations_keep_every_soc_transition_and_power_receipt`.
- [Trust tests](../../tests/test_gx_trust.py) include `test_mqtt_checks_peer_before_connect_packet_on_every_handshake`.
- [Telemetry tests](../../tests/test_gx_telemetry.py) include `test_native_control_uses_reports_with_disabled_renamed_and_unavailable_mirrors`. Check `test_runtime_guard_discovered_after_setup_stays_required_across_reload` in [GX setup](../../tests/test_gx_flow.py).
