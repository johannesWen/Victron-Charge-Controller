# Home Assistant lifecycle

Read this when changing startup, reload, shutdown or listener ownership. The [manifest](../../custom_components/victron_charge_control/manifest.json) declares a single config entry, local push and a WebSocket API dependency. The entry and the integration have different lifetimes.

## Ownership

| Lifetime | Owner and responsibility |
| --- | --- |
| HA process | [async_setup](../../custom_components/victron_charge_control/__init__.py) sets up the domain dictionary, WebSocket commands, authenticated HTTP views and [bundled card](../frontend/architecture.md). A dashboard may load before an entry is ready. |
| GX connection | [GXRuntime](../../custom_components/victron_charge_control/victron/runtime.py) lives on `entry.runtime_data`. It owns local communication, safety state and GX administrator actions. |
| Controller | [VictronChargeControlCoordinator](../../custom_components/victron_charge_control/coordinator.py) lives in `hass.data[DOMAIN][entry.entry_id]`. Platforms retrieve it there. The dictionary also contains a card registration flag, so counting all keys gives the wrong service lifetime. |
| Diagnostics | [Recorder](../../custom_components/victron_charge_control/recording.py) belongs to the coordinator and registers its own unload callback. Recovery starts during entry setup even without an open dashboard. |

## Setup order matters

1. [async_setup_entry](../../custom_components/victron_charge_control/__init__.py) marks legacy entries for migration and starts the runtime. Trust or authentication failures trigger reauthentication, a conflicting identity or unsupported firmware raises a setup error, and connection failures allow retry. During pending migration the runtime stays offline. A GX entry without configured control can return before creating a coordinator.
2. Publish the coordinator before forwarding platforms so restore callbacks can reach it. Attach the runtime and run [coordinator setup](coordinator.md). This is a period when entity restoration can happen before the stored plan has loaded.
3. The coordinator installs state listeners, a minute tick and a separate replan listener. It loads the schedule under the control lock and refreshes before clearing `_suspend_save`. Early writes could overwrite stored edits. Start the [forecast coordinator](../../custom_components/victron_charge_control/forecast.py) after restoration so a slow forecast cannot delay control.
4. Initialize recorder status, publish any [Repair](configuration-and-migration.md) and register the shared schedule actions. WebSocket handlers resolve the current coordinator on demand, so they can survive a reload.

## Unwind and retry

A setup exception after publishing the coordinator removes it, stops the runtime and shuts down the coordinator. Normal unload first checks that platforms unloaded successfully. It then stops GX refresh and reconciles overrides before waiting for outstanding schedule and tariff saves. Preserve this order when adding awaits. The stop callback may also run on entry unload, so keep it idempotent.

Follow `async_shutdown` when adding listeners or tasks. Cancel subscriptions, stop forecast work and drain accepted saves before another coordinator can take over. Remove shared services when the last controller unloads and leave the boot-scoped card registration intact.

## Verification

Trace [test_platform_failure_allows_clean_setup_retry and unload failure](../../tests/test_init.py), [test_slow_forecast_setup_does_not_delay_restore_or_control](../../tests/test_coordinator.py), [shutdown during tariff writes](../../tests/test_tariffs.py) and [test_registration_survives_setup_unload_reload](../../tests/test_websocket_api.py). For HA and a simulated GX use [the flow fixtures](../../tests/test_gx_flow.py). See [fixture selection](../testing/strategy.md) for mocked coordinator tests.
