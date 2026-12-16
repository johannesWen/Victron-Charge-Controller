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

> [!WARNING]
> **Use at your own risk.** Victron Charge Controller is provided “as is” without any warranty.
> To the extent permitted by law, the authors and copyright holders accept no liability for any
> damage resulting from its use, including damage to batteries, inverters, or other equipment.
> See the [MIT License](LICENSE) for details.

**[Install Victron Charge Controller](https://johanneswen.github.io/Victron-Charge-Controller/getting-started/installation/)** · [Documentation](https://johanneswen.github.io/Victron-Charge-Controller/) · [Contributing](dev/README.md)

## Lovelace card views

| Overview | History |
| :---: | :---: |
| <img src="docs/assets/screenshots/overview_card.png" width="400" alt="Force Charge mode and the grid setpoint breakdown"> | <img src="docs/assets/screenshots/costs_card.png" width="370" alt="Daily electricity costs, revenue and net balance"> |

| Plan | Settings |
| :---: | :---: |
| <img src="docs/assets/screenshots/plan_card.png" width="376" alt="Electricity prices and scheduled charging and discharging for today and tomorrow"><br><br><img src="docs/assets/screenshots/forecast_card.png" width="376" alt="PV forecast overlaid on electricity prices for both days"> | <img src="docs/assets/screenshots/settings_card.png" width="390" alt="Battery limits, grid settings, price formulas and blocked hours"> |

## Prerequisites

| Component | Purpose |
| --- | --- |
| Home Assistant | Runs the integration and dashboard. |
| Victron GX (Built-in) | Provides battery data and writable power controls. |
| [EPEX Spot](https://github.com/mampfes/ha_epex_spot) | Provides hourly or 15-minute electricity prices for today and tomorrow. |
