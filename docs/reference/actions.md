# Actions

## Scheduled actions

The **Desired Action** sensor reports what the controller currently requests after permissions and SOC protection are applied.

| Action | Meaning |
| --- | --- |
| `charge` | Request charging from the grid. |
| `pv_charge` | Use solar surplus according to PV Charging Battery Share. |
| `discharge` | Request battery discharge or solar-only export at the SOC limit. |
| `idle` | Use the idle target as the starting point. Grid Consumer can adjust it in active control modes. |

`blocked` is a planning choice for whole-hour edits. It is not a reported Desired Action.
See [control modes](../operating-guides/choose-a-control-mode.md) for how the controller selects an action.

## Home Assistant actions

Use the following actions in automations or **Developer Tools → Actions**.

| Service | Description |
| --- | --- |
| `victron_charge_control.toggle_hour` | Cycle a whole local hour (all quarters and both DST occurrences) through `idle`, `charge`, `pv_charge`, `discharge`, `blocked`, and back to `idle`. |
| `victron_charge_control.set_hour_action` | Set a whole local hour to `idle`, `charge`, `pv_charge`, `discharge`, or `blocked`, including all quarters and both occurrences of a repeated DST hour. |
| `victron_charge_control.set_slot_action` | Set one exact current/future priced interval using aware `start_time` and `action`: `idle`, `charge`, `pv_charge`, or `discharge`. Invalid, unpriced, or past targets are rejected without changing the schedule. |
| `victron_charge_control.set_blocked_charging_hours` | Replace the list of charging-blocked hours. |
| `victron_charge_control.set_blocked_discharging_hours` | Replace the list of discharging-blocked hours. |
| `victron_charge_control.set_fixed_plan_hour` | Set a plan hour to `charge`, `pv_charge`, `discharge`, or `idle`. Creates the plan if needed. |
| `victron_charge_control.set_fixed_plan_name` | Set a plan name, up to 10 characters. Creates the plan if needed. An empty value clears the name. |
| `victron_charge_control.add_fixed_plan` | Create a new empty fixed plan. |
| `victron_charge_control.remove_fixed_plan` | Delete a fixed plan (deactivates it first when active). |
| `victron_charge_control.calculate_schedule` | Recalculate the automatic schedule from EPEX Spot prices. |
| `victron_charge_control.clear_schedule` | Clear scheduled and blocked hours. An active fixed plan still applies. |

## GX control actions

Administrators can use **Developer Tools → Actions** to inspect and operate the controller. Release and migration resume require direct administrator action. Automations cannot perform them.

| Action | Use |
| --- | --- |
| `victron_charge_control.gx_control_status` | Read channel health, mode, blockers, cleanup, measurements and [command outcomes](../dashboard-card.md#overview). |
| `victron_charge_control.set_gx_mode` | Pass a [control mode](entities.md) in `mode`. Selecting Off stops active refreshes. Selecting Auto normally rebuilds the plan. |
| `victron_charge_control.release_gx_stop` | After [resolving the stop](../troubleshooting.md#controller-switched-to-off-or-stopped-updating), pass the current `stop_id` from status. Control stays Off. |
| `victron_charge_control.resume_gx_mode` | For a [one-time migration resume](../getting-started/migration.md#check-what-was-restored), pass `resume_mode` from status as `mode`. Force modes also require `confirm_force: true` and can start immediately. |
