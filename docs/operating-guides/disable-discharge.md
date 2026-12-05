# Disable Discharge

Select the optional Maximum discharge power entity in the integration configuration, then enable Disable Discharge in the card's Settings view, directly below Charge Allowed and Discharge Allowed.
The switch defaults off and remembers its state after a restart.
It cannot be enabled without a configured entity; if that external entity becomes unavailable, you can still turn the switch off.

While enabled, the controller writes `0 W` every five seconds throughout regular Charge slots and Force Charge.
This remains active at Max SOC or with Charge Power set to zero. In Auto and Manual, it also remains active during a regular Charge slot with Charge Allowed off.
PV Charge is excluded. Existing SOC protection and other charging controls still apply.

Leaving the charging window, turning the switch off, selecting Off mode, or a watchdog stop releases the limit by writing `−1 W` (unlimited).
The previous numerical discharge limit is not restored.
An inactive value reported as `unknown` or null still accepts hold and release writes.
Missing or unavailable entities and failed writes are logged and retried while other controls continue.
Pending cleanup survives restart and reconfiguration, and orderly shutdown attempts to release the limit.
A Home Assistant crash or offline connection can leave the device's persistent limit in place until communication resumes and cleanup succeeds.
Existing settings and schedules remain saved.

See [Grid setpoints](../reference/grid-setpoints.md) for the separate grid targets that continue to apply during a discharge hold.
