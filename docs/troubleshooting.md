# Troubleshooting

## Controller switched to Off or stopped updating

1. Read the **Victron Charge Control** notification and [Overview](dashboard-card.md#overview). Note the previous mode, stop reason, current blocker and pending cleanup. Pause mode automations. Active refreshes stop, but an offline GX may retain an earlier request.
2. Restore the original GX connection. Both the MQTT Hub and the independent observation channel must be healthy. Check the installation, selected instances, SOC and permanent and RAM values. Follow the [single-writer checks](getting-started/installation.md#give-one-controller-access-to-ess-settings). A competing RAM override must become inactive. Investigate uncertain ownership with your installer.
3. Wait for fresh readings and verification of outstanding cleanup on the original targets. For example, if communication failed during a discharge hold and Dynamic ESS is now enabled, the controller waits without overwriting it. After the conflict clears, check permanent Idle, the RAM reset and [hold release](operating-guides/disable-discharge.md). Confirm no pending cleanup remains.
4. As an administrator, use **Overview → Clear stop to Off** or **Configure → Release the GX safety stop**. Review the current event again if it changed. Confirm the mode is still **Off**.
5. [Verify the installation](getting-started/verify.md) and choose a mode separately. A restart, reconnection or automation selecting Auto cannot clear the stop. Leave control Off if you cannot verify the GX.

### Watchdog and delayed reports

**Configure → Configure the startup grace period** allows 0–600 seconds for missing readings at startup (default 90, 0 disables the wait). Healthy readings end the grace period early. It never authorizes control with missing data. Losing either connection during active control stops refreshes immediately.

Check for invalid or stale SOC (outside 0–100% or older than 15 seconds), missing setpoints, unsafe ESS modes and competing writers. An explicitly inactive RAM override is valid for setup. It cannot confirm a numeric command.

**Waiting for permanent Idle** means active RAM requests are withheld until the bounded fallback matches. A permanent correction can take a minute to retry. Verification allows two seconds and up to two reads. Two consecutive RAM verification failures trip the watchdog. A deviation after confirmation prompts a fresh read and a repeated mismatch can signal another writer. Compare [command outcomes](dashboard-card.md#overview) separately from measured power.

## Cannot connect or authenticate

- No discovery? Check local MQTT access, address and port and try [manual setup](getting-started/setup.md#1-connect-to-a-local-gx). Confirm the broker identifies exactly one compatible installation.
- Token revoked or credentials rejected? Follow HA’s **Reconnect to the GX** prompt for this entry. For pairing, reopen the GX pairing window. Never copy a token from another integration.
- Certificate changed? Cancel on an unexplained change. After independently verifying a legitimate replacement certificate, confirm the new fingerprint for the affected service. Avoid switching to plaintext to work around a trust error.
- Address changed? SSDP can update a TLS address only after verifying the saved MQTT certificate and installation ID. For plaintext or absent discovery, use **Reconfigure**. If the ID differs, stop and check the address or follow [GX replacement](getting-started/migration.md#replace-a-gx).

## Grid power unavailable

Check the selected meter and phase count. Losing L2 on a three-phase source invalidates the entire total even if another meter is available. Restore all selected readings. With [Measured Grid Import Limit](reference/grid-setpoints.md#measured-grid-import-limit) enabled, missing grid power pauses grid charging. A recovered meter alone cannot clear a safety stop.

## Unexpected power readings

1. Compare **Desired Action** and **Target Setpoint** with the **Overview** calculation. Target Setpoint is net grid power in W. Battery power and grid power have different [sign conventions](reference/grid-setpoints.md#sign-convention).
2. Check SOC if the action is Idle. For scheduled Charge or Discharge in Auto or Manual, also check the corresponding permission switch. [Battery and Solar Control](operating-guides/battery-and-solar-control.md) explains hysteresis and solar-only export at Min SOC. Allow the confirmation delay after SOC recovery described under [Grid setpoints](reference/grid-setpoints.md#permanent-and-temporary-targets).
3. If the **Limits** term changes the target, check Min Grid Setpoint, Max Grid Setpoint, and reduced feed-in status. Compare the effective export price with the feed-in threshold.
4. If **Battery Power Control** is enabled, inspect the switch’s `feedback_source`, `feedback_status`, `power_w` (battery) and `grid_power_w`. For paired feedback, check that the latest grid and battery report timestamps are at most 12 seconds apart. See [Battery Power Control](operating-guides/battery-power-control.md) for units, signs and fallback behavior.
5. If **Grid Consumer** is enabled, check the load and solar surplus readings. See [Grid Consumer](operating-guides/grid-consumer.md) for the adjustment, delay, and fallback behavior.

## Missing prices or forecast

For gaps in the Plan price chart, check today’s and tomorrow’s published intervals in EPEX Spot. Check both sensor selections and both [price formulas](operating-guides/epex-price-formulas.md) when import and export differ. For a missing PV forecast, check Solar Forecast Status against the [Solcast status table](operating-guides/solcast-forecasts.md).

With price-based feed-in control enabled, **Price unavailable** leaves both export settings alone. Check the [last confirmed restriction](reference/grid-setpoints.md#grid-and-feed-in-limits) before interpreting export behavior.

## Upgrade interrupted or old card still visible

Return to [Repairs](getting-started/migration.md#connect-the-existing-entry) on the same entry. For a stale dashboard, reload the browser and check for manually added duplicate card resources. The bundled card uses a content-based cache key. Candidates may all show manifest version 3.0.0.

## Collect diagnostics

Open **Settings → Devices & services → Victron Charge Control** and choose **Download diagnostics** from the entry menu. Check the build tag and commit for release archives, content hash, library versions, channel health, sample ages, warnings, command results and last watchdog event. If setup is retrying offline, saved stop and cleanup information may still be available.

Review the redacted file before sharing it with a description and time of the failure. Keep credentials, pairing material, installation IDs, addresses, raw MQTT traffic and private entity names out of reports.
