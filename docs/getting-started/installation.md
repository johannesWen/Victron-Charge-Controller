# Installation

## Requirements

| Component | Purpose |
| --- | --- |
| Home Assistant | Runs the integration and dashboard. |
| Victron GX (Built-in) | Provides battery data and writable power controls. |
| [EPEX Spot](https://github.com/mampfes/ha_epex_spot) | Provides hourly or 15-minute electricity prices for today and tomorrow. |

## Install the integration

- **Home Assistant 2026.11 or later.** Open **Settings → Marketplace**, search for **Victron Charge Control**, and install it. On first install, the integration can load immediately. Restart Home Assistant if prompted.
- **Earlier versions.** Search for **Victron Charge Control** in HACS, install it, then restart Home Assistant.

[![Open the repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=johannesWen&repository=Victron-Charge-Controller&category=integration)

After installation, go to **Settings → Devices & services → Add integration** and select **Victron Charge Control**. Continue to [Initial setup](setup.md) to choose your entities.
