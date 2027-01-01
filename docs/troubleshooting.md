# Troubleshooting

## Controller switched to Off or stopped updating

1. Check the **Victron Charge Control** notification for the previous mode. In Overview, select the red exclamation mark or yellow triangle to open [Controller messages](dashboard-card.md#controller-messages). Check the stop reason, current blocker and pending cleanup. Pause mode automations. Active refreshes stop, but an offline GX may retain an earlier request.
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

1. Select **Grid Setpoint** in [Overview](dashboard-card.md#overview) and compare the calculation with **Desired Action** and **Target Setpoint**. Target Setpoint is net grid power in W. Battery power and grid power have different [sign conventions](reference/grid-setpoints.md#sign-convention).
2. Compare the active slot and permissions. If charging starts outside the plan, check [SOC Recovery](operating-guides/choose-a-control-mode.md#soc-recovery). For missing or replaced intervals, check [fixed plans and Replan Hours](operating-guides/fixed-plans.md). If the action is Idle, check [SOC hysteresis](operating-guides/battery-and-solar-control.md) and the [restart delay after a Max SOC stop](reference/grid-setpoints.md#permanent-and-temporary-targets).
3. If the dialog shows a value in parentheses, a limit changed the target. Check Min Grid Setpoint, Max Grid Setpoint, and reduced feed-in status. Compare the effective export price with the feed-in threshold.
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

### Read a saved recording

Open **Diagnostics** in the [dashboard card](dashboard-card.md) and inspect a saved recording. The baseline is the first snapshot. Each sample is a full snapshot at the selected interval. Change rows contain just the inputs reported or fields that changed between samples. A repeat with the same value still refreshes the report time. Read rows in sequence order, especially when times coincide or the local clock changes. The controller handles each GX report first, so an updated action can appear just before the report row. Check the report’s receipt time when comparing the two.

| Reading | How to interpret it |
| --- | --- |
| Grid power | Positive W means import, negative W means export. Check **Grid source** first. An external HA sensor or the selected GX meter can supply the total. For a phase sum, compare the selected phase count with the reported count and check each required phase. The oldest contributing power report sets the age of the sum. A missing phase leaves the total blank even if the meter has a value. |
| Battery power and SOC | Positive W means charging, negative W means discharging. SOC, the configured ESS minimum and the active ESS limit are separate percentages. Compare these with the controller’s Min SOC, Max SOC and hysteresis settings. |
| Grid Consumer and feedback | External kW readings are converted to W. Check the load and offset separately. Feedback source and status show whether Battery Power Control uses battery readings alone or pairs them with grid readings. `feedback_battery_power` and `feedback_grid_power` show the readings it accepted, with their original timestamps. Grid feedback is inactive in battery-only mode. The latest battery and grid readings can be newer while the controller waits for power to settle or for the next feedback interval. |
| Solar | Compare instantaneous surplus with the controller’s 15-minute rolling mean. The current PV forecast is the cached average power for the half-hour in W. Check forecast status if no estimate is available. |
| Energy and prices | Import and export are the selected cumulative meter readings in kWh. Grid energy import, export, cost and revenue are the controller’s accumulated totals in kWh and EUR. Buy and sell prices use EUR/kWh, so 5 ct/kWh appears as 0.05 EUR/kWh. |
| GX settings | An inactive RAM override has no numeric value. A zero setpoint is a real observation. Maximum feed-in of 0 W prevents export and −1 means unlimited. An observed setting alone cannot identify the writer or establish achieved power. |

A **valid** zero counts as a reading. Other states have a null measurement. **Missing** means there is no report, **removed** means a source was explicitly withdrawn, and **unavailable** means a known source cannot supply a value. **Invalid** indicates malformed data, incompatible units or a rejected value. **Inactive** indicates an unused override or feature. **Stale** indicates an expired reading. **Disconnected** means the GX session cannot supply current evidence. External sensors may still report.

GX times are UTC receipt times from the local observer. The GX supplies no separate source timestamp for these readings. For HA inputs, the HA report time is also the receipt time. Forecast age uses the source update time when available. Derived values may have no independent timestamp. A sample with unavailable inputs still counts as a received row. A gap indicates missing evidence. Check dropped samples and events separately before drawing conclusions.

### Interpret recording findings

Select a finding in **Diagnostics** and use its UTC timestamp and sequence number to locate the supporting evidence. Compare decisions, effective commands and readbacks before drawing conclusions. A successful readback confirms an observed setting. Load, solar production and response delays can all affect measured power. A difference between power and target alone never establishes a fault, and a setting change cannot identify a writer.

Home Assistant checks saved evidence locally, including for manual recordings with automatic recording disabled. Reviewing findings sends no commands or requests to the GX. [Automatic triggers](dashboard-card.md#automatic-recording) decide when to capture evidence. The following **version 1** rules apply when reviewing it.

| Severity | Finding | Rule |
| --- | --- | --- |
| Critical | Watchdog stop | First recorded active safety latch, then each new activation after release. Check the recorded stop reason. A latch can already be active at the start of the interval. |
| Warning | Verification mismatch | A command ended in mismatch. Compare the valid readback with the effective device target after limits and rounding. An intermediate readback can still change before the verification deadline. |
| Warning | Command failed or timed out | One failed command or expired verification deadline. The second and subsequent consecutive timeouts for the same role show as **Repeated timeouts**. Confirmation, a verified recheck, mismatch, failure, cancellation or supersession breaks the run. |
| Warning | Possible competing writer | The recorded RAM ownership check flagged a conflict after a reread. The writer remains unknown. Review other controllers and the GX safety rows. |
| Warning | Stale or unavailable sensor | First occurrence and each change into stale, missing, unavailable, removed, invalid or disconnected status for SOC, battery power, selected grid power, solar surplus or Grid Consumer power. Inactive inputs and valid zeroes are excluded. Staleness uses the recorded source check. |
| Warning | Action oscillation | Six switches back and forth between the same two Desired Actions within 120 seconds. |
| Warning | Target oscillation | Six successive target changes of at least 500 W each, alternating direction within 120 seconds. A smaller change breaks the run. |
| Observation | Large target changes | Four changes of at least 1,000 W each within 120 seconds, in any direction. Check schedule and setting changes. |
| Observation | Frequent SOC protection | Three entries into Min SOC, Max SOC or solar-only protection within 600 seconds. Each must follow an unprotected decision. Holding a limit or switching between protective stages counts only once. |
| Warning or observation | Recording gap | Each recorded interruption shows its included span, known drops and whether loss is uncertain. Planned periods without samples during cooldown are observations. Other gaps are warnings. |

Time limits run from the first counted change to the last, inclusive. Repeated equal decisions add no changes. Each completed group starts a fresh count for that rule. A decision without dispatch, including Off, resets the decision patterns. SOC protection also resets action and target patterns. For example, [solar-only discharge](dashboard-card.md#explain-a-setpoint) can reduce export by 3,000 W while Desired Action stays Discharge.

The card, copied report and ZIP use the same rules. Choose the same interval for comparison. **Preceding seconds** expands the interval. Linked rows marked as earlier context do not contribute to findings. A gap resets all comparisons. Severity totals cover the entire included interval, with details for the first 50 findings in sequence order. Narrow the interval to investigate later events, allowing enough earlier time to include the first change in a group.

### Follow GX commands and safety stops

In **Diagnostics → Saved recordings → Inspect**, use **Recorded row** to follow the sequence between samples. A recording keeps collecting while control is Off, a stop is latched or the GX is disconnected. The first GX health row shows the starting state. An **existing** command predates the recording and may lack its decision or original limits.

1. Find the **sent** row for permanent Idle, the RAM setpoint, discharge hold, maximum feed-in or DC PV feed-in. Compare **Requested** with **Effective**, the grid bounds, the verified export limit and the device step. A blocked or suppressed request did not cause a write. For example, an unchanged target can wait until refresh is due.
2. Follow the same command reference through readbacks and verification attempts. A refresh with the same value has a new reference. A superseded or cancelled command cannot claim a later observation. Use the decision reference when available. Cleanup may have no planning decision.
3. Compare **Observed** and its receipt time with the send time. **Confirmed** means a matching observation in the verification window. It cannot identify the writer or prove the power achieved. **Measured grid** and **Measured battery** are separate readings available at that event. A delayed or missing reading can leave a mismatch or timeout even when a later report matches.
4. After two consecutive RAM verification failures, follow the **GX safety stop** rows. Check the previous mode, reason, last communication, channel health, guards, missing required inputs, conflicts, warnings and pending cleanup. A reconnect can restore readings while guards still block cleanup. The latch can remain after cleanup finishes. Recording and inspection never release it.
