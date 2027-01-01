# Initial setup

For a new installation, open **Settings → Devices & services**. Confirm the discovered GX (SSDP) or choose **Add integration → Victron Charge Control** for manual setup. [Upgrading from v2](migration.md) opens the same wizard through Repairs.

## 1. Connect to a local GX

Check the discovered address or enter a bare hostname or IP address without a scheme, port or path. Enter the MQTT port separately or leave it blank for the default. On recent GX models see **Settings → Integrations → MQTT Access** in the [GX manual](https://www.victronenergy.com/media/pg/Cerbo_GX/en/configuration.html).

| Connection security | Steps |
| --- | --- |
| GX token pairing over TLS | Preferred from Venus OS 3.80. When prompted, open the pairing window on the GX and continue before it closes. Pairing uses HTTPS (default 443) and creates a dedicated, revocable controller token. If MQTT is disabled, pairing may enable MQTT access for paired devices only. MQTT uses TLS (default 8883). |
| Username and password over TLS | Enable compatible local MQTT access on the GX. Enter the MQTT credentials after certificate verification (default port 8883). |
| Plaintext without credentials | Explicit insecure option (default 1883). Anyone with network access may be able to read or alter traffic. No authentication, encryption or automatic downgrade. |

**Verify HTTPS and MQTT certificates separately.** Self-signed or changed certificates can prompt for confirmation. On a trusted LAN, compare each prompted SHA-256 fingerprint with an independently verified value for that service from your installer or administrator. Cancel if a fingerprint differs unexpectedly. Each TLS connection checks its own saved certificate before sending secrets. The integration stores credentials in the HA config entry. Protect HA storage and backups, and keep tokens and passwords out of dashboards and support requests.

## 2. Review GX capabilities

The capability check is read-only. It sends no ESS setting commands. Pairing in step 1 can already have changed access. During reconfiguration, an active controller continues to run while you review the readings.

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
- With [SOC Recovery](../operating-guides/choose-a-control-mode.md#soc-recovery) enabled and Charge Allowed on, Auto and Manual can charge outside a Charge slot, even during Discharge. Recovery starts 1–4 percentage points below the configured GX minimum (default 2) and targets 0–4 points above it (default 1), subject to Max SOC. Disabling recovery hides both offsets and keeps their saved values.
- Check [power ranges](../reference/defaults.md). Lowering a range can clamp saved values.

## 5. Confirm the controller settings

Review the GX identity, security, sources, prices, limits and **Control mode**. The wizard reads the GX again after step 4. **GX snapshot** shows the check time in UTC. If you leave the form open, select **Refresh GX readings without saving** and submit to see a new snapshot.

When you use the phase sum, a missing phase makes that sum unavailable. An unknown ESS check means the GX did not provide usable evidence. A conflict such as **Dynamic ESS enabled** means another control setting needs attention. Resolve unknown checks and conflicts before activation. You can save for monitoring while control is blocked.

Saving rechecks the GX and HA inputs. Changed service instances return you to step 2. If a second meter appears, confirm your explicit choice or select a meter if the wizard had picked one automatically. Check the other values carried forward. If the ESS checks or control mode change, review step 5 again.

- **Same GX and control services.** An active mode can resume with the new limits after reload if cleanup and safety checks pass. For example, suppose Force Charge requests 3,000 W and you lower the power range to 1,234 W. After resetting the old RAM target, the controller can resume Force Charge and request 1,234 W. Select Off first if you want control to stay Off.
- **New or replacement target.** Control starts Off. Changing the GX, Settings instance or RAM override instance requires checking the original target for outstanding overrides. Cleanup cannot transfer to the replacement.
- **Upgrade from v2.** Control stays Off through cancellation, restart and migration. **Saved v2 mode** identifies a separate resume offer. Check [Repairs](migration.md#check-what-was-restored) for any previous discharge override or mode to resume. Resuming a forced mode requires extra confirmation.

[Verify your setup](verify.md) before choosing an active mode. A safety stop needs [separate release](../troubleshooting.md#controller-switched-to-off-or-stopped-updating), which leaves control Off.

Later, use **Configure → Edit prices, inputs and power ranges** for HA inputs and limits. Use the entry menu’s **Reconfigure** for connection, service instances, grid source, phase count, meter or recovery selection.
