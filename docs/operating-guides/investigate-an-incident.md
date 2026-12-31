# Investigate a charging incident

For a GX safety stop, follow the [safety stop checks](../troubleshooting.md#controller-switched-to-off-or-stopped-updating). Saving evidence leaves the stop in place.

## Preserve the evidence

Open the [Diagnostics card](../dashboard-card.md#diagnostics) as an active Home Assistant administrator. All cards share one recorder. Recording, automatic capture and the ring buffer start off.

| Situation | What to do |
| --- | --- |
| The event just happened | Expand **Recent history** and select **Save Recent History** before the [ring history](../dashboard-card.md#recent-history-and-markers) expires or you reload. Leave Lookback blank to save all available history. |
| A recording is running | Select **Mark Event**. Keep identifiers and credentials out of notes. Allow time for readback and recovery before **Stop & Save**. |
| Nothing was recording or buffered | Save the [standard HA diagnostics](../troubleshooting.md#collect-diagnostics) for the latest GX status. Past commands may already be missing. Start a 15-minute High Detail recording if you expect another occurrence. |
| The problem is intermittent | Review [automatic triggers and thresholds](../dashboard-card.md#automatic-recording). Try GX disconnect with a 15-minute ring and five minutes afterwards. Check actual coverage. Repeats during cooldown share the incident. |

Protect the saved recording before changing retention. The default limits are 7 days, 20 recordings and 500 MB. Active and protected data count against the limits. Check [measured resource use](../reference/diagnostics-load.md) and leave free disk space for exports.

## Explain a change in power

1. Expand **Saved recordings**, find the recording and open **Inspect → Charts & findings**. Select a marker or [finding](../troubleshooting.md#interpret-recording-findings). Extend the range back to the last good reading and forward to the GX response. Check gaps, missing events and the quality of each input.
2. Open [Last decision](../dashboard-card.md#explain-a-setpoint). Compare its time, slot, permissions, SOC protection and limits with the previous decision. If charging paused under the [measured import limit](../reference/grid-setpoints.md#measured-grid-import-limit), check for a missing phase. It can leave grid power unknown even when the meter still reports a total.
3. Compare the calculated target with the [command and readback](../troubleshooting.md#follow-gx-commands-and-safety-stops), then check measured grid and battery power. A matching readback confirms a setting. Loads and response time still affect power.
4. Choose **Export this range → Preview export**. Check times and context. Leave **Support** selected and notes off. Review the [report and ZIP](../dashboard-card.md#download-or-copy-an-incident) locally. Keep production archives and Personal originals private. Timestamps, prices and power can reveal routines. For a bug report, share the minimum reviewed details and a [synthetic example](../reference/diagnostics-regression.md).

## Watch for missing evidence

Use the [recording actions](../reference/actions.md#diagnostic-recording) in automations, or enable the [optional entities and storage alert](../reference/entities.md#recording-diagnostics). Check **Recording Error**, **Dropped Samples** and `recording_status` for storage errors, dropped events or unknown loss.

After a restart, check the [recovered recording](../reference/actions.md#storage-and-interruptions) for a gap. Only an unexpired manual timer resumes. The ring starts empty. If storage failed, check free space, directory access and protected recordings. Retry `recording_status` and inspect the last saved rows before starting again.
