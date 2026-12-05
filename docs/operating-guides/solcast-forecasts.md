# Solcast forecasts

If [Solcast PV Solar Forecast](https://github.com/BJReplay/ha-solcast-solar) is installed, the controller finds it automatically.
Use Solcast forecast is enabled by default.
You can turn it off under Settings → Devices & Services → Victron Charge Control → Configure.
No extra API key or entity selection is needed.

The controller reads forecasts for today and tomorrow from the local Solcast cache every five minutes.
It makes no extra cloud requests.
Forecasts appear in the Plan card but do not change charging decisions or saved schedules.

Use these sensors to find forecast problems:

| Sensor | Meaning |
| --- | --- |
| Solar Forecast Status | Whether the forecast is ready. See the states below. |
| Solar Forecast Last Updated | The timestamp from Solcast, not the last controller update. |
| Solar Forecast Coverage | Hours of continuous forecast data from now, up to the end of tomorrow. |

| Status | Meaning or action |
| --- | --- |
| `disabled` | Turn on Use Solcast forecast to read forecasts. |
| `not_detected` | If you want forecasts, install and configure Solcast. |
| `unavailable` | Make sure that Solcast loads and provides cached forecasts and an update timestamp. |
| `invalid_data` | Solcast returned invalid forecast data. Make sure that the installed versions are compatible. |
| `incomplete` | Forecast data has gaps before the end of tomorrow. |
| `stale` | The Solcast timestamp is older than 36 hours. Review its update configuration. |
| `ready` | Forecast data covers the remaining time through tomorrow and is no older than 36 hours. |

Forecast failures disable the PV forecast view. They do not trigger the battery safety stop.

See [Dashboard card](../dashboard-card.md#plan) to open the PV forecast view.
