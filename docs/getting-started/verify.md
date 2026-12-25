# Verify your setup

Keep control **Off** and pause automations that select a mode. These checks use existing readings. No forced charge or discharge is needed.

1. Open **Settings → Devices & services → Victron Charge Control**. Confirm the entry loaded. Check **GX connection**, **Last GX communication** and **Control Mode**. A connected GX can still have [control conflicts](installation.md#give-one-controller-access-to-ess-settings).
2. In [Overview](../dashboard-card.md#overview), compare battery SOC (0–100%) and the observed values for **Permanent AC power** and **RAM grid setpoint** with the correct GX. The HA sensor **Observed RAM setpoint** can show inactive RAM as `unknown` with `observation_state: inactive`. Investigate any unexplained active override. Off alone cannot prove the GX returned to Idle.
3. Check all expected phases and meter readings. Grid watts are positive for import, battery watts positive for charging. Compare optional Grid Consumer, solar surplus and cumulative import/export kWh with their sources.
4. Check **Plan** against the published prices and time zone. In **Developer Tools → States**, compare the Current Price sensor’s `import_price_eur_per_kwh` and `export_price_eur_per_kwh` with your tariff. For example, 25 ct/kWh appears as `0.25`. Zero and negative rates are valid.
5. Check SOC limits, hysteresis, Idle, grid bounds, feed-in limits and permissions. Review [blocked or missing inputs](../troubleshooting.md) and wait for pending cleanup to finish. A matching GX setting cannot guarantee measured power.

After an upgrade, [verify restored data and review the previous mode](migration.md#check-what-was-restored). Otherwise, when ready, [choose a control mode](../operating-guides/choose-a-control-mode.md).
