# Dashboard card

This guide covers the **v3.0.0 candidate**. For stable v2, see the [v2.5.0 card](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/dashboard-card.md). [Check compatibility before installing v3](getting-started/installation.md) or [upgrade the existing entry through Repairs](getting-started/migration.md).

The integration loads the dashboard card automatically.
No manual Lovelace resource entry is needed.
In the dashboard editor, select Add Card and search for Victron Charge Controller.

You can also use YAML:

```yaml
type: custom:victron-charge-controller-card
title: Victron Charge Control
entity_prefix: victron_charge_control
view: settings
```

Use `entity_prefix` to match the prefix of your integration’s entities. If you have renamed them, check the IDs in **Developer Tools → States**.

Choose a view in the card editor or with the `view` field:

| View | Purpose |
| --- | --- |
| `overview` | Select the control mode, set permissions for scheduled Charge and Discharge, and see the grid target calculation. |
| `settings` | Adjust power limits, price limits, and other controls. This is the default view. |
| `plan` | View prices, edit the schedule for today and tomorrow, and manage fixed plans. |
| `history` | View grid cost, revenue, import, and export by day, week, month, or year. |
| `diagnostics` | Record measurements and inspect saved readings as a Home Assistant administrator. |

The screenshots show the v3 card with synthetic Home Assistant data. Every view shows the GX connection beside Help. Green means connected, red means disconnected and gray means the status is unavailable. A green icon can appear while control is blocked.

## Controller status

Select the title of any view to show **Desired action** and **Feed-in limit**. Select it again to hide the details. This only changes the display. The compact header hides **Idle** and **Default**. It still shows active requests, including SOC recovery targets, and a reduced feed-in limit. A dash means the value is unavailable or blocked. Open [Controller messages](#controller-messages) for details.

**Idle** means the controller is requesting neither charge nor discharge. Power can still flow. **Off** identifies the control mode. **Default** describes the controller's feed-in status. The GX can still have a [reduced limit](reference/grid-setpoints.md#grid-and-feed-in-limits). To check the device setting, expand **GX status** in Overview and read **Observed** for **Maximum feed-in**.

## Controller messages

A yellow triangle indicates warnings such as paused SOC recovery, pending cleanup or an unavailable feed-in price. A red exclamation mark indicates errors such as a safety stop, GX disconnection or a failed service call. Both icons can appear together. They pulse gently unless reduced motion is enabled.

Select either icon to see **Controller messages**. The dialog lists errors first, then warnings. It updates as new readings arrive. Check the stop reason, current blocker, pending cleanup and any **Repairs** link before changing mode. Press Escape, select the close button or tap outside the dialog to return to the card. Closing the dialog leaves the controller and any safety stop unchanged.

<figure markdown="1">

![Controller messages with a green GX connection icon, a Dynamic ESS safety stop and pending cleanup of Permanent AC power and the RAM grid setpoint](assets/screenshots/controller_messages.png)

<figcaption>The GX is online. Dynamic ESS triggered a safety stop. Permanent AC power and the RAM grid setpoint still need cleanup.</figcaption>
</figure>

A **Safety stop** keeps the controller Off. **Pending cleanup** lists settings the controller still needs to check, restore or release. Here it must verify the permanent Idle setting before resetting the temporary RAM setpoint.

Once the fault is resolved and cleanup is complete, the stop remains latched. An administrator can select [Clear stop to Off](troubleshooting.md#controller-switched-to-off-or-stopped-updating). Select a mode separately to resume control.

## Overview

<figure markdown="1">

![Overview with the title expanded to show Charging and Default, Force Charge and Battery Power Control selected, a 5,000 W Grid Setpoint and GX status expanded](assets/screenshots/overview_card.png)

<figcaption>The GX reports a 5,000 W RAM setting. The meters show 4,200 W of grid import and 1,200 W of battery charging.</figcaption>
</figure>

Expand **GX status** at the bottom of Overview to compare each command with its latest observation and age. The [message icons](#controller-messages) remain visible for safety stops and pending cleanup when this section is closed.

| Display | How to read it |
| --- | --- |
| Requested | Target for the latest command, before final device limits. For RAM, the controller may already have applied the grid bounds. |
| Effective | Bounded command after applicable controller and GX limits and device step. Temporary caps leave saved settings intact. |
| Observed | Latest reported GX setting. It can differ from an earlier confirmed value. |
| Measured grid power and Measured battery power | Meter readings in watts. Positive values indicate import and charging respectively. Check the ages and **Last communication**. |

**Confirmed** means the GX reported a matching setting. It cannot prove who wrote the value, that an override was renewed or that the system delivered the requested power.

A command may be pending, sent, confirmed, blocked or failed. A mismatch means a different numeric value was observed. A timeout means no qualifying match arrived in time. Expand **Unavailable capabilities** for missing inputs. See [migration](getting-started/migration.md#check-what-was-restored) for **Resume previous Auto**.

Charge Allowed and Discharge Allowed apply to scheduled Charge and Discharge in Auto and Manual. With Charge Allowed on, [SOC Recovery](operating-guides/choose-a-control-mode.md#soc-recovery) can request grid charging even during Discharge. Check the recovery target and any pause message. Changing the switches during a Force mode affects Auto and Manual when you return.

### Grid Setpoint

The number beside **Grid Setpoint** is the current net grid target in watts, even if Home Assistant displays the sensor in kW. Positive values request import and negative values request export. **0 W** requests zero net flow. A dash means the target is unavailable.

Select the underlined **Grid Setpoint** title to see the live calculation. If a limit changes the target, the original result appears in parentheses. If the calculation is missing, the card still shows the target when available. Press Escape, select the close button or tap outside to return to the title.

<figure markdown="1">

![Grid Setpoint dialog showing 5,000 W (6,000 W), a +3,000 W setting and +3,000 W of measured grid minus battery feedback](assets/screenshots/grid_setpoint.png)

<figcaption>Max Grid Setpoint caps the 6,000 W calculation at 5,000 W. Home Assistant reports this target as 5 kW.</figcaption>
</figure>

In this Force Charge example, **Charge Power** requests 3,000 W of battery charging. The paired readings give **4,200 W − 1,200 W = +3,000 W** of feedback. Adding that correction to the setting gives 6,000 W before the limit. The resulting 5,000 W target is the **Requested** value in the RAM row above.

With [battery-only feedback](operating-guides/battery-power-control.md#battery-only-feedback), the dialog shows **Applied grid baseline − battery**. The baseline is the last grid setting successfully sent when the controller accepted the battery reading. **GX status** may already show a newer RAM command. Both methods subtract measured battery power. A zero feedback term stays hidden.

Check [Grid setpoints](reference/grid-setpoints.md) to interpret the target, and [Choose a control mode](operating-guides/choose-a-control-mode.md) for the mode selector.

## Plan

<figure markdown="1">

![Plan in Price view with hourly prices, charge and discharge thresholds, planned actions and a Legend button beside Today](assets/screenshots/plan_card.png)

<figcaption>The dashed lines mark the 10 ct/kWh charge threshold and the 23 ct/kWh discharge threshold for both days.</figcaption>
</figure>

Select **Legend** at the right of the **Today** row to see what the colors, patterns and lines mean for both days. The legend follows the selected **Price** or **PV forecast** view. If only tomorrow has prices, **Legend** stays beside **Today**.

With an import or export price formula configured, the Plan card’s **Price** view shows two plots per day. **Import · Charging** shows the import forecast, charging cutoff and selected charging intervals. **Export · Discharging** shows the corresponding export values. For example, a fixed export formula of `100` appears at 100 ct/kWh for every interval with an export price. The highlighted intervals show when discharge is planned. The plots align by time. Each direction uses its own ct/kWh scale across Today and Tomorrow. Hover over or tap an hour to see both prices and the planned action for each interval. Missing prices appear as gaps.

Without a price formula, Price view shows one combined plot per day. If a separate export sensor is selected, discharge bars use its price.

Use the switch between the euro and solar icons to select **PV forecast**. The forecast and its legend remain available without prices. Hours without a price cannot be edited.

<figure markdown="1">

![Plan with PV forecast selected, two yellow Solcast estimates over the price bars and energy totals for both days](assets/screenshots/forecast_card.png)

<figcaption>The right axis shows forecast power in kW. The daily totals above each chart show energy in kWh.</figcaption>
</figure>

<div class="grid" markdown>

<figure markdown="1">

![Price legend with action colors, blocked-hour patterns, the current interval and dashed threshold lines](assets/screenshots/plan_legend.png)

<figcaption>Price shows charge and discharge thresholds.</figcaption>
</figure>

<figure markdown="1">

![PV forecast legend with action colors, blocked-hour patterns, the current interval and two yellow estimates](assets/screenshots/forecast_legend.png)

<figcaption>PV forecast shows the main and lower estimates.</figcaption>
</figure>

</div>

Press Escape, select the close button or tap outside to dismiss the legend. Moving the card closes the legend and returns Plan to **Price**. Select **PV forecast** again if needed, then reopen **Legend**.

Each EPEX Spot input is detected automatically as 15-minute or 60-minute data. The planner ranks each direction’s whole source intervals, including when the two sensors have different resolutions.
In a detected 15-minute feed, entries without `end_time` use the quarter-hour cadence. True hourly periods mixed into that feed require an explicit `end_time`.
Plan uses the Home Assistant time zone even when your browser uses a different zone. Tooltip and picker times include UTC offsets to distinguish repeated times when daylight saving ends. Spring and fall days retain their actual 23 or 25 hours.

To view or edit an hour:

- Tap or click an hour in Price or PV forecast to show its information. Press and hold or right-click to open its interval picker, or focus the hour and press Enter or Space.
- All available quarters start selected. Deselect any quarters you want to leave unchanged, then choose Charge, PV, Discharge, or Idle to apply only to the selection.
- Past intervals and missing prices are shown disabled; the current partially elapsed quarter stays editable. Reopening the picker selects all available intervals again.
- Hourly feeds show one whole-hour choice. Mixed feeds retain their actual interval bounds. Times include UTC offsets so repeated DST hours can be edited separately.
- Escape, the close button, or clicking outside closes the picker. Each selected interval is saved separately; if a call fails, the picker reports partial results and does not automatically retry.

Both charts fit the full day within the card width. Each hour block contains one hourly bar or four separate 15-minute columns, each with its own action. The whole hour is the chart selection target; quarter choices use full-size buttons in the picker.
Missing prices remain read-only gaps, and past periods cannot be edited. Switch back to Price to edit price limits.
Recurring fixed plans, blocked hours, and recalculation-hour chips remain whole local hours; both occurrences of a repeated hour use those rules.
If Solcast data becomes unusable, the card returns to Price.

Select a saved plan tab or **+** beside **Auto** to manage [fixed plans](operating-guides/fixed-plans.md). Editing an active template leaves the applied hours unchanged until reapplication. To change one date immediately, use the picker on the **Auto** tab, even in Manual mode. Reapplying a template can override the edit.

## Costs and energy

<figure markdown="1">

![History with EUR and Day selected, hourly cost and revenue bars and a net balance of +0.36 EUR](assets/screenshots/costs_card.png)

<figcaption>Revenue of 2.34 EUR minus costs of 1.98 EUR gives a net gain of 0.36 EUR for the selected day.</figcaption>
</figure>

Select **EUR** for cost and revenue or **kWh** for import and export. If one pair of sensors is missing, you can still select the other pair. Choose a day, week, month, or year and use the period arrows to see earlier data. The summary shows the two totals for the period and their difference, labeled **Net**. Tap or click a bar to inspect a single interval.

See [Cost and energy tracking](operating-guides/cost-and-energy-tracking.md) for the required meters and how negative prices contribute to cost or revenue.

## Settings

<figure markdown="1">

![Settings showing power and SOC sliders, grid bounds, Auto thresholds, price formulas, feed-in controls, blocked hours and Replan Hours](assets/screenshots/settings_card.png)

<figcaption>Charge Power is 3,000 W, Max Grid Setpoint is 5,000 W and the selected recalculation hour is 18:00.</figcaption>
</figure>

Scroll to the relevant group to adjust SOC limits, charge and discharge power, Auto scheduling thresholds, grid setpoint bounds, feed-in limits, or [price formulas](operating-guides/epex-price-formulas.md). Use [Defaults](reference/defaults.md) to check initial values and the allowed power ranges.

**Battery Power Control**, **Grid Consumer** and **Measured Grid Import Limit** require an available power reading to switch on from the card. If the reading disappears, you can still switch the function off. Switches show the state reported by Home Assistant. Tap or hover over the setting name to see the entity ID of an external meter or load sensor.

Hold a slider for one second, drag it and release to save. Each drag needs a new hold. With a keyboard, use the arrow keys to preview a value, then press Enter to save or Escape to cancel. Leaving the slider cancels a keyboard preview. An unavailable value appears as a dash and disables the slider.

If Home Assistant rejects a price formula, the field keeps your draft and displays an error. Correct the formula and press Enter or leave the field to retry. Press Escape in the field to discard the draft.

Under **Replan Hours**, use **Recalculation Hours** to set [daily refreshes](operating-guides/fixed-plans.md#replan-hours) in Home Assistant local time. The default is 18:00. Deselect every hour to disable timed updates. In Manual, a refresh clears regular Charge and Discharge, keeps unexpired manual PV Charge and reapplies the active template.

[Blocked Hours](operating-guides/choose-a-control-mode.md#blocked-hours) affect Auto’s price choices. Explicit slots, fixed plans and Force modes can still use those hours. The card sends changes to each hour list in order. Check the selected hours after a failed save.

## Diagnostics

If you just noticed unexpected power or a GX stop, [preserve the evidence and investigate](operating-guides/investigate-an-incident.md).

<figure markdown="1">

![Diagnostics with a one-hour High Detail recording ready to start and one saved recording](assets/screenshots/diagnostics_card.png)

<figcaption>Timed recording is idle. High Detail samples once per second after you select Start recording.</figcaption>
</figure>

Select **Diagnostics** in the editor or set `view: diagnostics`. Recording starts off. **Recent history** and **Saved recordings** start collapsed. Their headings show the available buffer time when enabled, the number of saved recordings and storage used. All cards for the integration share one recorder, and Home Assistant saves your duration and profile for the next recording.

1. Choose **15 min**, **1 h** (default), **6 h** or **24 h**, or enter a whole number from 15 to 1,440 minutes.
2. Select **High Detail** for a sample every second (default), **Standard** for every 5 seconds or **Long Term** for every 30 seconds. Longer intervals reduce storage use. Changes and repeated input reports can also appear between samples.
3. Select **Start recording**. You can close the browser. Recording continues if control switches to Off or the GX disconnects. A second start leaves the current session running.
4. Wait for the timer or select **Stop & Save** to finish early. Expand **Saved recordings** and select **Inspect**. Use the page arrows or enter a page number, then choose a **Recorded row**. Expand a reading to see its source, quality, age and available report and receipt times.

Recordings stay on the Home Assistant host, separate from HA Recorder and the standard diagnostics download. Keep them private. Even filtered readings, prices and exact times can reveal household activity. For automation, see [Diagnostic recording actions](reference/actions.md#diagnostic-recording).

### Recent history and markers

Expand **Recent history** and select **Enable ring buffer** to start capturing recent history in memory. It starts off. Choose 5, 15 (default), 30 or 60 minutes. The buffer takes a snapshot every second and keeps events between samples. It discards the oldest history when it reaches the selected duration or 32 MB. Check the available time, especially after startup or a burst of reports. Disabling the buffer, restarting Home Assistant or reloading the integration clears unsaved history. Home Assistant remembers your settings. If a saved buffer duration is unreadable or invalid, the buffer stays off until you enable it again.

Select **Mark Event** to flag an observation in the timed recording, the ring buffer or both. A marker in the buffer alone expires with the surrounding history. The optional private note accepts up to 500 characters. The card sends and retrieves notes through authenticated HTTP requests so the text stays out of WebSocket debug logs. Leave credentials and identifiers out. To see the precise UTC time, local offset and note, inspect the saved recording and select the marker under **Recorded row**.

Select **Save Recent History** to create a private recording without emptying the buffer or interrupting a timed session. Leave **Lookback** blank for all available history or enter 1–60 minutes. Check the saved start and end times. **Truncated** means the available window was shorter than requested. Rows labeled as earlier context retain their original timestamps so you can interpret the first readings.

### Automatic recording

Automatic recording starts **Off**. As an administrator, expand **Automatic recording** in Diagnostics. The settings apply to all cards and survive restarts.

1. Choose **Before incident** (0–60 minutes, default 15), **After incident** (0–30 minutes, default 5) and **Same-fault cooldown** (1–1,440 minutes, default 15).
2. Select individual triggers. Arming with positive history requires an enabled ring covering that period. Review the proposed ring duration before selecting **Enable … min ring and arm**. To avoid a ring, choose zero minutes before the incident. With both windows at zero, the recorder saves the current evidence and incident marker immediately.
3. Select **Arm automatic recording** if the ring is already sufficient or unnecessary. To increase history while armed, enlarge the ring first. Disarming leaves any running session and ring intact.

The rules below collect evidence only. They never issue commands or change protection. Selecting Off or reaching an ordinary SOC cutoff alone does not trigger a capture.

| Rules v1 | Selected initially | Condition |
| --- | --- | --- |
| Watchdog trip | Yes | A new latched safety stop |
| GX disconnect | Yes | Connected GX becomes disconnected |
| Repeated verification failures | Yes | Two consecutive failed commands, mismatches or timeouts for the same role without a successful verification |
| Control conflict | Yes | A new control ownership conflict or GX guard conflict |
| Required sensor unavailable | Yes | A required GX input becomes unavailable while connected |
| Repeated action changes | No | Six changes of Desired Action within 120 seconds |
| Setpoint oscillation | No | Six consecutive alternating target steps of at least 500 W each within 120 seconds |
| Battery feedback unavailable | No | Decisions still show fallback at least 30 seconds after it began |
| Measured import above ceiling | No | With control and the measured import limit enabled, at least three distinct valid reports spanning 10 seconds or more, each at least 250 W above Max Grid Setpoint, with at most 30 seconds between reports |

An inactive dispatch or SOC protection resets the action and oscillation counts. A missing or lower meter reading resets the import check. These thresholds help exclude ordinary fluctuations.

Open **Incident timeline** to compare available and requested coverage. The recorder adds available earlier ring history once at one-second resolution and keeps the selected profile for live sampling. If a timed recording is already running, it keeps the later of its deadline and the requested end. **Stop & Save** marks shortened post-event coverage. A restart clears the ring, marks the gap and saves an interrupted automatic recording as partial. Only a manual timer with time remaining resumes.

The first occurrence starts a fixed cooldown for that fault. Repeats and recoveries stay with the original capture without extending its deadline or sending another notification. After sampling ends, **No samples** labels the gap to each additional event. The timeline holds up to 64 events per recording. Further events during sampling can still appear in the detailed rows. A different fault can start a new capture or extend a running one. To bound fault loops, automatic sampling ends within one hour and manual extensions within 30 minutes of the original deadline. Storage limits still apply. Home Assistant posts one notification when the grouped incident recording is ready.

### Managing saved recordings

In **Saved recordings**, compare the sample counts and percentage with the size and loss indicators. Select **Protect Recording** to keep evidence through automatic cleanup. **Unprotect** makes it eligible for cleanup immediately. To remove a recording yourself, choose **Delete recording** and then **Confirm deletion**. This also works for a protected recording. Only active administrators can manage saved recordings.

Open **Recording storage limits** to change the shared defaults of 7 days, 500 MB and 20 recordings. Lower limits can immediately remove older, unprotected recordings. See [Storage and interruptions](reference/actions.md#storage-and-interruptions) for cleanup order, restart gaps and recovery.

### Reading a recording

The first row is the baseline. A sample is a snapshot at the configured interval. A change row contains only the affected inputs. Times are UTC with subsecond precision. The local UTC offset distinguishes repeated hours around daylight saving time. Sequence numbers order rows and elapsed seconds measure time since the recording started.

**Samples** shows received rows divided by expected rows. For example, ten seconds at Standard yields two expected samples. A sample with an unavailable battery still counts. A missed sample reduces the count. Check **Dropped samples**, **Dropped events** and gap rows separately. **Unknown loss** means the exact amount of missing evidence is uncertain.

- **0 W** is a measured zero. Missing, removed, unavailable, disconnected, invalid, stale and inactive readings carry their own labels. Check the source and age before interpreting a value.
- Positive grid power means import and positive battery power means charging. Negative values mean export and discharge, respectively. Check the selected grid source and the individual phases when comparing meter and aggregate power.
- SOC and its limits are percentages. Energy is in kWh. Costs and revenue use EUR. Multiply prices in EUR/kWh by 100 to compare them with ct/kWh in Plan.
- A target setpoint is a request. Compare it with measured power and check the GX status independently. A recorder error concerns data capture. Review any GX safety stop separately.

### Charts & findings

1. Under **Saved recordings**, select **Inspect** and then **Charts & findings**. Select a [finding](troubleshooting.md#interpret-recording-findings) or use **Jump to marker** to open the original event. Tap any chart or move the cursor to inspect the last row at or before that UTC time. **Previous row** and **Next row** step through the original evidence.
2. Compare **Scheduled demand** with **Desired Action** and **Dispatch**. In Auto and Manual, demand reflects the recorded slot after permissions and before SOC protection. **Fixed plan** identifies the selected preset when present. A gap can hide later decisions or GX responses.
3. Move the cursor to one edge of the incident and select **Set start** or **Set end**. Repeat for the other edge. **Whole recording** resets the range. Long ranges retain extrema and group nearby markers. A count opens the first event in a group. For grouped gaps, only the first interval is shaded. Select **Zoom to grouped gaps** to inspect the others.
4. The card lists the first 50 findings and up to 100 linked command transitions per point. Narrow the range to see omitted evidence. Findings are recalculated for each range, so a pattern that began earlier may disappear. Choose **Export this range**, then **Preview export** to check the interval and privacy choices before **Copy report** or **Download ZIP**.

### Explain a setpoint

Choose a **Recorded row** and check **Last decision**. Its sequence number and time belong to the controller decision, which may precede the selected measurement. A gap can hide later decisions. Before the first captured decision, the card reports that none is available. The card never reruns control or fills missing settings from the live installation.

For a GX command, **Linked decision** shows the decision that issued it. A write can appear just before its decision row, and a confirmation can arrive after newer decisions. If the link is missing or the recording lost that decision, the card shows it as unavailable. After a timeout, a late matching setting can trigger a **recheck**. **Recheck verified** records the later observation and leaves the original timeout in the timeline.

1. Open **Demand and SOC protection**. Compare the eligible charge, PV charge and discharge requests with the previous and current SOC latches. The provisional action can wait for confirmation. **Decision inputs and timers** shows the pending action, its start time, the confirmation interval and any recovery target or pause. An import pause can still change a confirmed charge to a published **Desired Action** of Idle.
2. Open **Setpoint calculation**. Add the signed base power, PV credit, negative solar surplus and Grid Consumer offset in W. Battery feedback can replace the solar and consumer terms. A measured import limit can use an estimated site load or a fallback correction instead. Compare the unconstrained sum with the **Limits** adjustment and the requested target. A feed-in restriction applies before the grid bounds. If control is blocked, the final **Target Setpoint** can return to Idle. A deadband can suppress a write even when the target changes.
3. Open **Settings at decision** to see the revision used at the time. Select a settings row to compare old and new values. The origin can be a user, an automation, the integration, a schedule, the watchdog or restoration. Unknown means the recorder lacks reliable attribution. Fixed plans use numbers. Names, user IDs and raw Home Assistant contexts are excluded.
4. Compare the prices in **Settings at decision** in EUR/kWh with the decision’s sell price in ct/kWh. A price outage appears from the first decision affected. **Last auto plan** shows the actual planner inputs and effective thresholds when planning ran during capture. A restored schedule can predate capture. Price, slot and forecast lists each keep up to 256 intervals, with omitted counts for longer lists.

For example, with Min SOC at 20%, hysteresis at 2% and 1,500 W solar surplus, falling to 20.1% from above 22% can yield −3,000 W base power plus −1,500 W surplus, or −4,500 W. Reaching 20% switches to solar only. Returning to 20.1% then gives 0 W base power plus −1,500 W surplus. **Desired Action** can remain Discharge in both cases. Full battery discharge resumes strictly above 22% if other protections allow it.

### Download or copy an incident

Under **Saved recordings**, choose **Export recording**. Leave both times blank to include the whole recording, or enter one or both bounds using an ISO date and time with a UTC offset. Both endpoints are included. For example, `2027-10-31T02:15:00+02:00` and `2027-10-31T02:15:00+01:00` are one hour apart in Berlin. Use `Z` for UTC. Copy the full timestamp, including fractional seconds, to select an exact marker.

Set **Preceding seconds** to include earlier activity, up to 86,400 seconds. Select **Preview export** and check the actual UTC interval, sample completeness, losses and missing context. Available history limits the interval. The export can include an earlier decision, settings revision or linked write with its original time and sequence. These rows carry `context: true` and are excluded from interval counts. The initial readings reflect the latest available values at the start. Missing context means the recording cannot establish part of the initial state.

- **Support** is preselected. Both Support and Personal keep numbered plan references. The recorder omits personal plan names at collection.
- Both variants preserve event markers and omit comments by default. **Include note text once** applies to the next ZIP or report. Review the text for identifiers and credentials. Exact times, prices and consumption patterns can reveal household activity even without comments.
- Choose **Download ZIP** or **Copy report**. Copy uses the same filtered Markdown as the ZIP. A browser without clipboard access displays the report so you can select the text. An active Home Assistant administrator account is required for every request. There is no automatic upload or public download link.

Version 1 ZIPs include the following files.

| Member | How to use it |
| --- | --- |
| `metadata.json` | Check the capture environment, version, UTC interval, profile, units, signs and coverage. The High Detail history prefix and sampling duration are listed separately. |
| `configuration.json` | Start with the effective readings and technical settings. Follow later revision IDs in the events. |
| `measurements.csv` | Plot a reading alongside its unit and state. A blank numeric value can mean unavailable or inactive. A recorded zero is a value. |
| `decisions.jsonl` | Inspect the recorded demand, SOC protection, calculation and settings revision. |
| `commands.jsonl` | Match transitions by command ID, then follow the decision ID. A matching readback confirms an observed setting only. |
| `events.jsonl` | Read safety, marker, settings, incident, input and gap events in sequence. Follow the incident ID through trigger, repeat and recovery. |
| `diagnostics.json` | Check the last available technical status, capabilities, interval counters and watchdog evidence. |
| `report.md` | Review the environment, settings, losses, first 50 [findings and thresholds](troubleshooting.md#interpret-recording-findings) and first 200 relevant events before sharing. |

The exporter reads version 1 and older unversioned recordings. Older recordings may lack capture environment details. For unsupported formats, **Download Personal original** saves the entire private recording without filtering, including any notes. Keep this archive private. It contains the original catalog record in `summary.json` and the stored blocks in `evidence.bin`. Each block starts with two unsigned 64-bit big-endian integers giving the final sequence and byte length, followed by its unchanged bytes. Use a compatible release to interpret it.

Only one export runs at a time. ZIP creation needs temporary free space on the Home Assistant host. If space is low, retry with a shorter interval. Export leaves the recording unchanged. Normal retention still applies, so protect important captures before exporting. The standard Home Assistant diagnostics download remains separate.
