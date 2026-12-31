# Initial setup

For a new installation, open **Settings → Devices & services**. Confirm the discovered GX (SSDP) or choose **Add integration → Victron Charge Control** for manual setup. [Upgrading from v2](migration.md) opens the same wizard through Repairs. Discovery reads capabilities without trial ESS writes.

## 1. Connect to a local GX

Check the discovered address or enter a bare hostname or IP address without a scheme, port or path. Enter the MQTT port separately or leave it blank for the default. On recent GX models see **Settings → Integrations → MQTT Access** in the [GX manual](https://www.victronenergy.com/media/pg/Cerbo_GX/en/configuration.html).

| Connection security | Steps |
| --- | --- |
| GX token pairing over TLS | Preferred from Venus OS 3.80. When prompted, open the pairing window on the GX and continue before it closes. Pairing uses HTTPS (default 443) and creates a dedicated, revocable controller token. It may change disabled MQTT to paired devices only. MQTT uses TLS (default 8883). |
| Username and password over TLS | Enable compatible local MQTT access on the GX. Enter the MQTT credentials after certificate verification (default port 8883). |
| Plaintext without credentials | Explicit insecure option (default 1883). Anyone with network access may be able to read or alter traffic. No authentication, encryption or automatic downgrade. |

**Verify HTTPS and MQTT certificates separately.** Self-signed or changed certificates can prompt for confirmation. On a trusted LAN, compare each prompted SHA-256 fingerprint with an independently verified value for that service from your installer or administrator. Cancel if a fingerprint differs unexpectedly. Each TLS connection checks its own saved certificate before sending secrets. The integration stores credentials in the HA config entry. Protect HA storage and backups, and keep tokens and passwords out of dashboards and support requests.

## 2. Review GX capabilities

Match the model, installation ID and Venus OS version to your GX. The wizard shows a single Settings or RAM override service automatically. `0` is a valid service ID. If several instances appear, choose the correct one for each service. Open **Technical details and GX readings** to compare them. Check the [required readings and ESS mode](installation.md#check-compatibility). If the available instances change during setup, review them again.

If a GX grid meter is available, choose it for cumulative import and export counters or select **No GX meter**. Choose grid power separately.

| Grid power source | What to check |
| --- | --- |
| Sum of all confirmed phases | Confirm one phase (L1) or three (L1–L3). A missing phase or changed phase count invalidates the total. |
| Selected meter total | Choose the GX grid meter that covers all controlled phases. |
| External Home Assistant grid power sensor | Select an independent net grid power sensor in step 4. |
| No GX grid power | Skip grid power feedback and measured import limiting. Energy tracking is independent. |

The selected source stays fixed through outages. Confirm the phase count when using the phase sum. The wizard offers **Use configured ESS minimum for SOC recovery** when a configured minimum is available. Verify the minimum for your chosen Settings instance before enabling it. If recovery was already enabled and the minimum is missing, restore the reading or explicitly disable recovery. The changing BatteryLife active limit is diagnostic. Both readings are read-only.

## 3. EPEX Spot and tariffs

Select an import sensor in ct/kWh or EUR/kWh with forecast intervals. Export uses the same market data unless you select another sensor. Enter [formulas](../operating-guides/epex-price-formulas.md) in ct/kWh, such as `price + 5` or `25` for a fixed rate. Blank formulas use the sensor prices.

## 4. External inputs and power ranges

- For external grid power use net W or kW across all controlled phases, positive for import and negative for export. For energy choose distinct cumulative kWh counters. Leave either counter blank to use that direction from the selected GX meter, if available.
- Optionally select [Grid Consumer](../operating-guides/grid-consumer.md) load in W or kW, [solar surplus](../operating-guides/battery-and-solar-control.md) in W and cached [Solcast forecasts](../operating-guides/solcast-forecasts.md).
- With recovery enabled, Auto and Manual can charge when Charge Allowed is on. Recovery starts 1–4 percentage points below the configured GX minimum (default 2) and targets 0–4 points above it (default 1), subject to Max SOC. Disabling recovery hides both offsets and keeps their saved values.
- Check [power ranges](../reference/defaults.md). Lowering a range can clamp saved values.

## 5. Confirm the controller settings

Review the GX identity, security, selected sources, prices, limits and conflicts. New, migrated and replacement controllers start **Off**. [Verify your setup](verify.md) before activation.

Later, use **Configure → Edit prices, inputs and power ranges** for HA inputs and limits. Use the entry menu’s **Reconfigure** for connection, service instances, grid source, phase count, meter or recovery selection.
