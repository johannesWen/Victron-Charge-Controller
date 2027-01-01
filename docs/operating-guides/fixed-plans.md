# Fixed plans

A fixed plan is a daily template of whole hours in the Home Assistant time zone. You can save up to eight plans, name each with up to ten characters and activate one at a time. Open the **Auto** tab of the [Plan card](../dashboard-card.md#plan) to check the schedule for today and tomorrow, even in Manual mode. Switching tabs leaves the control mode unchanged.

## Apply a plan and change it

Suppose you want to charge at 04:00 every day. **Activation and deactivation affect both days**, even when you are looking at tomorrow. They can change the current slot immediately. Check today’s schedule before switching plans.

1. Select **+** beside **Auto** or open a saved plan. Select **04** in **Charging**. You can also choose **PV Charging** or **Discharging**. Each hour has one action.
2. Select **Inactive** to activate the plan. Check the **Auto** tab. The controller applies 04:00–05:00 to today and tomorrow, replacing any overlapping action. Other hours keep their existing choices.
3. Return to the active template and select **04** in **Discharging**. The template now says Discharge. **The already applied hours still say Charge** until you reapply the plan or change those individual slots.
4. To apply the new template, use **Recalculate** in Auto with current or future prices. In Manual, deactivate and reactivate the plan, or wait for the next [timed refresh](#replan-hours). Check the **Auto** tab again. It should now show Discharge at 04:00.
5. For a one-off exception, open tomorrow’s 04:00 picker on the **Auto** tab. With 15-minute prices, select only 04:15–04:30 and choose **Idle**. The selected interval changes immediately. The other three quarters and the template stay on Discharge. Applying the fixed plan again can cover that exception.

If you edit a slot already in progress, the next control update can use the change. Before making a change, check [permissions, SOC Recovery and limits](choose-a-control-mode.md). A slot alone cannot guarantee measured power.

## Deactivate a plan

Press **Active** to remove the fixed hours. In Manual this reveals the underlying schedule, including individual edits that have survived any resets. In Auto the controller also tries to recalculate from available prices, so the resulting schedule can differ from the one you had before activation. Deleting the active template deactivates it first.

## Replan Hours

In **Settings → Replan Hours → Recalculation Hours**, select when to refresh the schedule each day. The Home Assistant **Replan Hours** text entity takes whole hours from 0 to 23, separated by commas. The initial setting is `18` for **18:00 Home Assistant local time**. For 07:00 and 18:00 use `7, 18`. An empty list turns off timed refreshes.

| At each selected hour | What changes |
| --- | --- |
| Auto | Rebuilds regular Charge and Discharge from available prices, keeps manual PV Charge and reapplies the active template. Without any current or future prices, the remaining schedule stays in place. |
| Manual | Clears regular Charge and Discharge, including future choices. Keeps unexpired manual PV Charge and reapplies the active template. A fixed hour can cover a retained PV Charge slot. |

**Recalculate** only rebuilds a schedule in Auto with usable prices. It can replace individual Charge and Discharge choices even if timed refreshes are off. **Clear Schedule** removes regular and PV slots and both lists of [blocked hours](choose-a-control-mode.md#blocked-hours), then reapplies any active template.
