# Installation

**v3.0.0 candidate** · For stable v2, follow the [v2.5.0 installation](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/getting-started/installation.md) and [entity setup](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/getting-started/setup.md).

!!! warning "Already running v2?"
    Follow [Upgrade from v2 and roll back](migration.md) before changing any files. Pause mode automations and competing ESS writers. Select Off, restart Home Assistant on v2 and verify Off before making a full backup with history. Keep your existing entry.

## Check compatibility

| Component | Requirement for v3 |
| --- | --- |
| Home Assistant | 2026.12.0 or later. One controller per HA instance, bound to one local GX installation. |
| Victron GX | Venus OS 3.50–3.79 with the required capabilities, or 3.80 and later with token pairing preferred where available. Development focuses on 3.85+. Earlier than 3.50 is unsupported. |
| ESS | Battery state of charge (SOC), permanent AC power setpoint, temporary AC grid setpoint in RAM and maximum feed-in. Review [exclusive control](#give-one-controller-access-to-ess-settings) before activation. |
| [EPEX Spot](https://github.com/mampfes/ha_epex_spot) | Import sensor in ct/kWh or EUR/kWh with hourly or 15-minute price intervals, even for a fixed tariff. Export can use the same sensor or a separate one. |

HA connects directly to the GX MQTT broker on your LAN. No HA MQTT integration, intermediary Victron integration or VRM account is required. Broker bridges, cloud control and multiple installations are unsupported. Firmware alone cannot establish that the GX exposes all required settings. Candidate testing uses a [simulated GX](https://github.com/johannesWen/Victron-Charge-Controller/blob/main/dev/gx/README.md) and cannot certify physical behavior.

## Give one controller access to ESS settings

Before activating control, check **Settings → System Setup → ESS** on the GX. See the [GX manual](https://www.victronenergy.com/media/pg/Cerbo_GX/en/configuration.html) for menu details. The controller requires **Optimized with BatteryLife** or **Optimized without BatteryLife**. It cannot change ESS modes. Keep it Off if the site needs External control, Keep batteries charged, Dynamic ESS or native scheduled charging.

- Disable Dynamic ESS and **all five** native charge slots, even outside their active windows. Missing required checks and conflicts block control. You can still monitor a configured installation.
- Disable HA automations, scripts, Node-RED flows and other clients that write the permanent AC power setpoint, RAM AC grid setpoint, maximum feed-in, RAM maximum discharge override or DC-coupled PV feed-in switch. Other integrations may monitor readings.
- Check for previous overrides on the original GX. If ownership is uncertain, stay Off and consult the installer. A matching report cannot identify the writer.

## Install v3

1. Choose the intended **v3.0.0-rc.N** pre-release on [GitHub Releases](https://github.com/johannesWen/Victron-Charge-Controller/releases) when available. Choose v2 for stable installations.
2. Download its `victron_charge_control.zip` asset. Extract its contents into the HA configuration directory under `custom_components/victron_charge_control/`. Check that `manifest.json`, `build.json` and `static/` are directly inside that folder. Avoid nesting another component folder.
3. Restart HA. For a new installation, open **Settings → Devices & services** and [connect your GX](setup.md). For an upgrade, continue in [Repairs](migration.md#connect-the-existing-entry).
4. [Verify your setup](verify.md) while Off. The integration includes the [dashboard card](../dashboard-card.md). If an older card appears, [check the build and refresh the browser](../troubleshooting.md#upgrade-interrupted-or-old-card-still-visible).

!!! warning "Use at your own risk"
    Victron Charge Controller is provided “as is” without any warranty. To the extent permitted by law, the authors and copyright holders accept no liability for damage resulting from its use, including damage to batteries, inverters or other equipment. See the [MIT License](https://github.com/johannesWen/Victron-Charge-Controller/blob/main/LICENSE).
