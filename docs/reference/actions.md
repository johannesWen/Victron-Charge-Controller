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
| `victron_charge_control.set_fixed_plan_hour` | Set a template hour to `charge`, `pv_charge`, `discharge` or `idle`. Creates the plan if needed. Applied hours stay in place until [reapplication](../operating-guides/fixed-plans.md). |
| `victron_charge_control.set_fixed_plan_name` | Set a plan name, up to 10 characters. Creates the plan if needed. An empty value clears the name. |
| `victron_charge_control.add_fixed_plan` | Create a new empty fixed plan. |
| `victron_charge_control.remove_fixed_plan` | Delete a fixed plan (deactivates it first when active). |
| `victron_charge_control.calculate_schedule` | Recalculate in Auto with available EPEX Spot prices. Reapplies the active fixed plan on success. |
| `victron_charge_control.clear_schedule` | Clear scheduled and blocked hours. An active fixed plan still applies. |

## GX control actions

Administrators can use **Developer Tools → Actions** to inspect and operate the controller. Release and migration resume require direct administrator action. Automations cannot perform them.

| Action | Use |
| --- | --- |
| `victron_charge_control.gx_control_status` | Read channel health, mode, blockers, cleanup, measurements and [command outcomes](../dashboard-card.md#overview). |
| `victron_charge_control.set_gx_mode` | Pass a [control mode](entities.md) in `mode`. Selecting Off stops active refreshes. Selecting Auto normally rebuilds the plan. |
| `victron_charge_control.release_gx_stop` | After [resolving the stop](../troubleshooting.md#controller-switched-to-off-or-stopped-updating), pass the current `stop_id` from status. Control stays Off. |
| `victron_charge_control.resume_gx_mode` | For a [one-time migration resume](../getting-started/migration.md#check-what-was-restored), pass `resume_mode` from status as `mode`. Force modes also require `confirm_force: true` and can start immediately. |

## Diagnostic recording

Open **Diagnostics** in the [dashboard card](../dashboard-card.md) to choose shared defaults, start or stop recording, and inspect saved readings. Recording starts idle on installation and upgrade. No browser needs to stay open. Switching control to Off or losing contact with the GX leaves the timer running.

Active administrators and Home Assistant automations can use these actions. User-initiated actions require an active administrator account. Only active administrators can change defaults or browse the catalog and readings.

| Action | Inputs and result |
| --- | --- |
| `victron_charge_control.start_recording` | Optional `duration_minutes` (whole minutes from 15 to 1,440) and `profile`. Returns the session ID and UTC deadline. Overrides apply only to this session. A second start fails and leaves the first recording unchanged. |
| `victron_charge_control.stop_recording` | No inputs. Stop and save early. Returns the session summary, including any loss or error. Fails if idle. |
| `victron_charge_control.recording_status` | No inputs. Returns the active or most recent session, ring coverage and storage status. |
| `victron_charge_control.mark_event` | Optional `comment` of up to 500 plain-text characters. Marks the active recording, the enabled ring buffer or both. Returns operational status. Fails if neither is available. Leave credentials and identifiers out. |
| `victron_charge_control.save_ring_buffer` | Optional `lookback_minutes` (1–60 whole minutes). Omit to save all available history. Returns a new private session with `reason: ring`, `session_id`, UTC `started_at` and `ended_at`, `duration_seconds`, requested `lookback_minutes` and `truncated`. Fails if the buffer is empty. |

The initial duration is 60 minutes. Choose `high_detail` (every second, the initial default), `standard` (every 5 seconds) or `long_term` (every 30 seconds). All profiles include the starting state and observed input changes between samples.

For example, use this step in an automation sequence to record six hours. The response is available as `capture` in later steps.

```yaml
- action: victron_charge_control.start_recording
  data:
    duration_minutes: 360
    profile: standard
  response_variable: capture
```

For an incident automation, enable the [ring buffer](../dashboard-card.md#recent-history-and-markers) first. These steps mark the incident and save up to ten minutes, leaving any timed recording running.

```yaml
- action: victron_charge_control.mark_event
  data:
    comment: "Unexpected change in grid power"
- action: victron_charge_control.save_ring_buffer
  data:
    lookback_minutes: 10
  response_variable: history
```

All five actions return operational fields only when a response is requested. Keep automation definitions and traces private because they can contain the action inputs.

- `ring_enabled` and `ring_minutes` describe the shared configuration. Check `ring_started_at` and `ring_coverage_seconds` for current availability, `ring_bytes` for budgeted memory use and `ring_memory_limited` for early eviction. A saved window is `truncated` if its duration falls short of the requested lookback or, when omitted, the configured duration.

- `active`, `session_id`, `started_at`, `deadline`, `profile`, `duration_minutes`, `elapsed_seconds` and `remaining_seconds` describe timing. Check `active` before using the deadline. For timed sessions, the final `reason` is `completed`, `stopped`, `interrupted` or `error`.
- Compare `samples` with `expected_samples`. A sample is due at each full interval after the starting state. Unavailable inputs still count as recorded samples. A missing row increments `dropped_samples`. Missing changes count separately in `dropped_events`. A true `unknown_loss` means additional losses cannot be counted reliably.
- `size_bytes` measures compressed session data. `storage_bytes` includes the database and indexes. `recording_count` counts saved sessions. Check `last_error` for recording failures independently of GX control status. Automations can use `last_error_code` to distinguish failures without matching message text.

### Storage and interruptions

The integration stores settings and compressed recordings privately under `.victron_charge_control/` in the Home Assistant configuration directory, independently of Home Assistant Recorder. Under **Diagnostics → Recording storage limits**, set the retention period (1–30 days), database size (100–2,000 MB) and recording count (1–100). The defaults are 7 days, 500 MB and 20 recordings. All cards share these settings.

Home Assistant removes expired, unprotected recordings first. It then removes the oldest eligible recordings until the database fits both limits. Active and protected recordings count toward the limits and survive automatic cleanup. If the remaining data cannot fit, unprotect a saved recording or increase the limit. The writer reserves 128 MB of free space for temporary work and checks for additional space when upgrading older databases. High report rates can exhaust space before the deadline, even with a slower sample profile.

A slow writer can cause gaps. If a write fails, Home Assistant refuses a new recording or stops the affected recording and posts a notification. Check `last_error`, free disk space and verify that Home Assistant can read and write the private directory. The last committed evidence remains available when the storage is readable.

After a restart or integration reload, Home Assistant checks the saved evidence and marks the interruption as a gap. An intact timed recording resumes only until its original UTC deadline. If that deadline passed, Home Assistant closes the recording with the missed intervals marked. Interrupted finalization or a damaged checkpoint leaves a partial recording with actual sample counts. If a data block is damaged, the card shows the continuous history up to that block and flags unknown loss. Recovery leaves the control mode, safety stops and schedules alone.
