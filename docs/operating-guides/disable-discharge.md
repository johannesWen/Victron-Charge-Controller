# Disable Discharge

Check that the selected GX supports the RAM override `hub4/<instance>/Overrides/MaxDischargePower`. The persistent maximum discharge setting is separate and stays untouched. Enable **Disable Discharge** in Settings. It defaults off and remembers its state across restarts. You can turn the switch off during an outage.

With control available and the hold enabled, the controller requests `0 W` every five seconds throughout regular Charge slots and Force Charge.
This remains active at Max SOC or with Charge Power set to zero. In Auto and Manual, it also remains active during a regular Charge slot with Charge Allowed off.
PV Charge is excluded. Existing SOC protection and other charging controls still apply.

Leaving the charging window, disabling the switch, selecting Off or a watchdog stop requests release of an owned hold with `−1` (unlimited). The controller checks the observed override and avoids taking over an existing hold. A missing reading or ownership warning means you cannot rely on the hold or release.

Pending release survives restart. Shutdown attempts cleanup when possible. A disconnected GX can retain an override. Check the original installation, restore communication and resolve any competing control before expecting cleanup. Never assume a fixed expiry time. See [safety stop recovery](../troubleshooting.md#controller-switched-to-off-or-stopped-updating).

See [Grid setpoints](../reference/grid-setpoints.md) for the separate grid targets that continue to apply during a discharge hold.
