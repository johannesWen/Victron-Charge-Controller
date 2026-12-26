# Victron Charge Controller for Home Assistant

Victron Charge Controller schedules battery charging and discharging in Home Assistant.
It uses EPEX Spot prices to charge during cheap periods and discharge during expensive periods.
You can also set a schedule or control your Victron ESS from a dashboard or automation.

!!! info "v3.0.0 candidate · v2 remains stable"
    **Using v2?** Follow the [v2.5.0 installation](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/getting-started/installation.md), [entity setup](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/getting-started/setup.md) and [full guide](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/index.md).

    **Trying v3?** The controller connects directly to one local GX over MQTT. [Follow the v2 backup and upgrade steps](getting-started/migration.md) or [check compatibility for a new installation](getting-started/installation.md).

!!! warning "Use at your own risk."
    Victron Charge Controller is provided “as is” without any warranty.
    To the extent permitted by law, the authors and copyright holders accept no liability for any
    damage resulting from its use, including damage to batteries, inverters, or other equipment.
    See the [MIT License](https://github.com/johannesWen/Victron-Charge-Controller/blob/main/LICENSE) for details.

[Installation](getting-started/installation.md) · [Choose a control mode](operating-guides/choose-a-control-mode.md) · [Reference](reference/entities.md)

[Understand GX status and command results](dashboard-card.md#overview) · [Recover from a safety stop](troubleshooting.md#controller-switched-to-off-or-stopped-updating)

## Capabilities

The controller can:

- Choose charge and discharge hours automatically from electricity prices.
- Edit hours for today and tomorrow, or save a daily fixed plan.
- Start charging or discharging with force modes.
- Apply battery charge limits and grid power limits.
- Use spare solar power for charging and export.
- Reduce grid export when prices fall below your chosen limit.
- Account for a large load, such as an electric vehicle charger, with Grid Consumer.
- View Solcast forecasts and track grid energy costs.

Configuration, energy counters, and schedules survive Home Assistant restarts.
Restarting in Auto mode does not replace your saved schedule.

See the [dashboard card](dashboard-card.md) for all five views, [investigate a charging incident](operating-guides/investigate-an-incident.md) or [troubleshoot a setup problem](troubleshooting.md).

[Contributing](https://github.com/johannesWen/Victron-Charge-Controller/blob/main/dev/README.md)
