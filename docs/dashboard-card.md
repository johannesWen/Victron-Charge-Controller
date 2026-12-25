# Dashboard card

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

Every view shows GX connection and control status. **Connected** can appear alongside **Control blocked**. Check any safety stop, pending cleanup and links to Repairs before changing mode. The screenshots below predate v3 and omit the GX status displays.

## Overview

![Overview card with mode controls and a grid target breakdown](assets/screenshots/overview_card.png)

In **GX status**, compare each command with its latest observation and age.

| Display | How to read it |
| --- | --- |
| Requested | Target before the final command limits. Your configured charge power can differ after load and feedback adjustments. |
| Effective | Bounded command after applicable controller and GX limits and device step. Temporary caps leave saved settings intact. |
| Observed | Latest reported GX setting. It can differ from an earlier confirmed value. |
| Grid power and battery power | Measurements in W. Positive values indicate import and charging respectively. Check the ages and **Last communication**. |

For example, a 6,500 W request may be limited to 5,000 W. A fresh matching 5,000 W observation can confirm the setting while measured import is 4,200 W. **Confirmed** cannot prove who wrote a value, that an override was renewed or that the system achieved the target.

A command may be pending, sent, confirmed, blocked or failed. A mismatch means a different numeric value was observed. A timeout means no qualifying match arrived in time. Expand **Unavailable capabilities** for missing inputs. See [safety stop recovery](troubleshooting.md#controller-switched-to-off-or-stopped-updating) for **Clear stop to Off** and [migration](getting-started/migration.md#check-what-was-restored) for **Resume previous Auto**.

Charge Allowed and Discharge Allowed apply to scheduled Charge and Discharge in Auto and Manual. You can change them during either Force mode, and the latest settings apply when you return to Auto or Manual.

Overview shows how mode power, solar power, Grid Consumer, and signed battery feedback contribute to the grid target.
Zero battery feedback is hidden; older controller calculations without that term remain supported.
When a limit caps the target, the original result appears in parentheses, such as `5,000 W (6,000 W)`.

Check [Grid setpoints](reference/grid-setpoints.md) to interpret the target, and [Choose a control mode](operating-guides/choose-a-control-mode.md) for the mode selector.

## Plan

![Plan card with electricity prices and active schedule slots](assets/screenshots/plan_card.png)

With an import or export price formula configured, the Plan card’s **Price** view shows two plots per day. **Import · Charging** shows the import forecast, charging cutoff and selected charging intervals. **Export · Discharging** shows the corresponding export values. For example, a fixed export formula of `100` appears at 100 ct/kWh for every interval with an export price. The highlighted intervals show when discharge is planned. The plots align by time. Each direction uses its own ct/kWh scale across Today and Tomorrow. Hover over or tap an hour to see both prices and the planned action for each interval. Missing prices appear as gaps.

Without a price formula, Price view shows one combined plot per day. If a separate export sensor is selected, discharge bars use its price.

Switch to **PV forecast** to see the main Solcast forecast and a lower estimate alongside electricity price intervals.
Each EPEX Spot input is detected automatically as 15-minute or 60-minute data. The planner ranks each direction’s whole source intervals, including when the two sensors have different resolutions.
In a detected 15-minute feed, entries without `end_time` use the quarter-hour cadence. True hourly periods mixed into that feed require an explicit `end_time`.
It uses the Home Assistant time zone even when your browser uses a different zone. Tooltip and picker times include UTC offsets to distinguish repeated times when daylight saving ends. Spring and fall days retain their actual 23 or 25 hours.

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

Use the second page of the Plan card to edit [fixed plans](operating-guides/fixed-plans.md).

## Costs and energy

![History card showing costs and revenue](assets/screenshots/costs_card.png)

Select **EUR** for cost and revenue or **kWh** for import and export. Choose a day, week, month, or year and use the period arrows to see earlier data. The summary shows the two totals for the period and their difference, labeled **Net**. Tap or click a bar to inspect a single interval.

See [Cost and energy tracking](operating-guides/cost-and-energy-tracking.md) for the required meters and how negative prices contribute to cost or revenue.

## Settings

![Settings card showing limits and controls](assets/screenshots/settings_card.png)

Open the relevant group to adjust SOC limits, charge and discharge power, Auto scheduling thresholds, grid setpoint bounds, feed-in limits, or [price formulas](operating-guides/epex-price-formulas.md). Use [Defaults](reference/defaults.md) to check initial values and the allowed power ranges.
