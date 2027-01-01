<p align="center">
  <img src="https://raw.githubusercontent.com/johannesWen/Victron-Charge-Controller/main/custom_components/victron_charge_control/brand/icon.png" height="104" alt="Victron Charge Controller logo">
</p>

<h1 align="center">Victron Charge Controller for Home Assistant</h1>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Default-orange?style=flat-square" alt="HACS custom repository"></a>
  <a href="https://github.com/johannesWen/Victron-Charge-Controller/releases"><img src="https://img.shields.io/github/v/release/johannesWen/Victron-Charge-Controller?style=flat-square" alt="Latest release"></a>
  <a href="https://github.com/johannesWen/Victron-Charge-Controller/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/johannesWen/Victron-Charge-Controller/ci.yml?branch=main&style=flat-square&label=CI" alt="CI status"></a>
  <a href="https://github.com/johannesWen/Victron-Charge-Controller/blob/main/LICENSE"><img src="https://img.shields.io/github/license/johannesWen/Victron-Charge-Controller?style=flat-square" alt="License"></a>
  <a href="https://ko-fi.com/yoschi777"><img src="https://img.shields.io/badge/Ko--fi-Support-FF5E5B?style=flat-square&logo=kofi&logoColor=white" alt="Support me on Ko-fi"></a>
</p>

Victron Charge Controller schedules battery charging and discharging in Home Assistant.
It uses EPEX Spot prices to charge during cheap periods and discharge during expensive periods.
You can also set a schedule or control your Victron ESS from a dashboard or automation.

**v3.0.0 candidate** connects directly to one local Venus OS GX over MQTT. **v2 remains stable.**

- **Using v2?** Follow the [v2.5.0 installation](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/getting-started/installation.md), [entity setup](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/getting-started/setup.md) and [operating guides](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/index.md).
- **Upgrading from v2?** Read [Upgrade from v2 and roll back](docs/getting-started/migration.md) before changing files. Pause mode automations and competing ESS writers. Select Off, restart Home Assistant on v2 and verify Off, plans and totals. Make a full backup including Recorder history, save any external data and keep the key and v2 dependencies. Connect the existing entry through Repairs.
- **New installation?** Check [compatibility and single-writer rules](docs/getting-started/installation.md) before [connecting your GX](docs/getting-started/setup.md). Candidate testing uses a simulator. A matching GX report cannot prove actual power.

> [!WARNING]
> **Use at your own risk.** Victron Charge Controller is provided “as is” without any warranty.
> To the extent permitted by law, the authors and copyright holders accept no liability for any
> damage resulting from its use, including damage to batteries, inverters, or other equipment.
> See the [MIT License](LICENSE) for details.

[Documentation](https://johanneswen.github.io/Victron-Charge-Controller/) · [Contributing](dev/README.md)

## Lovelace card views

These v3 screenshots use synthetic Home Assistant data. The [dashboard guide](docs/dashboard-card.md) explains the five views and how to read GX settings and measurements.

| [Overview](docs/dashboard-card.md#overview) | [Grid Setpoint](docs/dashboard-card.md#grid-setpoint) and [controller messages](docs/dashboard-card.md#controller-messages) |
| :---: | :---: |
| <img src="docs/assets/screenshots/overview_card.png" width="400" alt="Force Charge with a 5,000 W RAM setting, 4,200 W measured grid import and 1,200 W measured battery charging"> | <img src="docs/assets/screenshots/grid_setpoint.png" width="300" alt="Grid Setpoint showing 5,000 W after limits and 6,000 W before limits, including measured grid minus battery feedback"><br><br><img src="docs/assets/screenshots/controller_messages.png" width="320" alt="A connected GX with a Dynamic ESS safety stop and pending cleanup of permanent AC power and the RAM grid setpoint"> |

| [Plan](docs/dashboard-card.md#plan) with Price and PV forecast | [Settings](docs/dashboard-card.md#settings) |
| :---: | :---: |
| <img src="docs/assets/screenshots/plan_card.png" width="400" alt="Hourly prices and charge and discharge thresholds for both days with Legend beside Today"><br><br><img src="docs/assets/screenshots/forecast_card.png" width="400" alt="Main and lower PV estimates over the price bars for today and tomorrow"> | <img src="docs/assets/screenshots/settings_card.png" width="376" alt="Power and SOC limits, price formulas, feed-in controls, blocked hours and an 18:00 recalculation"> |

| [History](docs/dashboard-card.md#costs-and-energy) | [Diagnostics](docs/dashboard-card.md#diagnostics) |
| :---: | :---: |
| <img src="docs/assets/screenshots/costs_card.png" width="390" alt="Hourly cost and revenue with a daily net gain of 0.36 EUR"> | <img src="docs/assets/screenshots/diagnostics_card.png" width="400" alt="A one-hour High Detail recording ready to start, one saved recording and automatic recording off"> |

## [Candidate prerequisites](docs/getting-started/installation.md#check-compatibility)

| Component | Purpose |
| --- | --- |
| Home Assistant 2026.12.0+ | Runs the integration and dashboard. |
| Local GX running Venus OS 3.50+ | Requires SOC, permanent and RAM grid setpoints, maximum feed-in and compatible ESS settings. Use one ESS writer. Prefer token pairing from 3.80. |
| [EPEX Spot](https://github.com/mampfes/ha_epex_spot) | Supplies the import price sensor and its hourly or 15-minute intervals, even for a fixed tariff. |
