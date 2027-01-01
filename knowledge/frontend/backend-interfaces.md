# Card and backend interfaces

Read this when a displayed value, write or permission changes. Start with the [card's entity and service helpers](../../frontend/src/victron-charge-controller-card.js) and trace the matching Python handler before changing the payload.

## Entity reads and writes

`_eid` builds `<domain>.<entity_prefix>_<key>` with default prefix `victron_charge_control`. Exact matches win, followed by numeric registry suffixes and then device-prefixed variants. The alias cache is scoped to the current snapshot. Use the same resolution for reads, writes and Recorder statistic IDs. Arbitrary renames can break matching.

Standard controls use HA entity services. See [services and entities](../integration/services-and-entities.md) for the corresponding platforms. Treat zero as data and an unavailable state as a reason to check whether the action is still safe. With a valid mode entity, Off remains selectable even when GX status is missing. Active modes require fresh readiness checks. Releasing a stop sends its current identifier and leaves the controller Off. Resuming a previously forced mode needs confirmation. `_runModeAction` invalidates cached status after the attempt.

[TargetSetpointSensor](../../custom_components/victron_charge_control/sensor.py)
publishes native watts. Home Assistant can change the state and its
`unit_of_measurement` together. In `_renderSetpoint`, convert that state once
for the heading and dialog. Leave the signed `calculation` attributes in W.
For example, the [Overview tests](../../frontend/test/overview-card.test.mjs)
expect 5 kW to display as 5,000 W with a pre-limit sum of 6,000 W.
Read `feedback_source` from the Battery Power Control switch.
`grid_and_battery` uses measured grid power. For `battery_only`, use the
baseline at the time of [feedback sampling](../domain/grid-setpoints.md#trace-the-calculation).
A later RAM send can change the next baseline without changing that sample.
See `test_reports_consumed_once_settle_from_write_and_equal_values_are_new`
in [battery tests](../../tests/test_battery_feedback.py). Both methods subtract
measured battery power. A missing source should never imply either method.

For Battery Power Control, Grid Consumer and Measured Grid Import Limit, `_powerSource` reads [switch attributes](../../custom_components/victron_charge_control/switch.py). Check `source_available` for battery and consumer power and `grid_source_available` for the import limit. Native GX inputs need no HA sensor mirror. Recheck before enabling, accept zero watts and allow an enabled switch to be turned off during a reading outage. The [card tests](../../frontend/test/overview-card.test.mjs) cover an outage between render and click.

`ha-switch` changes its own checked property before dispatching `change`. Read the requested state, restore the HA value and ignore duplicate requests for the current state. An arrow key can request the state already shown. Verify rejected calls and unavailable readings in the [browser fixture](../../frontend/test/dashboard-controls.browser.html).

## Schedule edits

The [text entities](../../custom_components/victron_charge_control/text.py) replace a complete list of blocked or replan hours on each write. Serialize writes per entity. While waiting, keep subsequent selections and removals separate so a failed write cannot replay a rejected edit. The latest accepted list bridges a delayed state update until confirmation or expiry. After success or rejection, apply queued clicks to a newer Home Assistant list when available, ignoring delayed echoes of earlier lists. These recurring hours are independent of fixed plan and individual slot edits.

[Plan sensor attributes](../../custom_components/victron_charge_control/sensor.py) carry the structured periods used by [normalizePlan](../../frontend/src/solar-forecast.mjs). [Local hour labels](../domain/scheduling.md) can repeat and an hour can contain several priced periods. Preserve the absolute start and end through picker selection. Revalidate against live data before applying an edit, including price availability, expiry and changed bounds.

Trace `_planHourGroups`, `_periodIdentity` and `_currentPickerPeriod` on
both Price and PV charts. Display HA-local times and preserve the offsets
that distinguish repeated hours. `_pickerRows` disables a source interval
that spans adjacent hours because an edit cannot target only its visible part.

`_setPlanSlotAction` sends `start_time` and `action` to [set_slot_action](../../custom_components/victron_charge_control/services.py). Legacy entries without a start timestamp fall back to `set_hour_action`. Recurring fixed plans retain hourly edits. Optimistic selections expire or reconcile with backend updates. A delayed failure must only roll back the matching pending edit, leaving newer choices and successful siblings intact.

## Requests outside entity state

[WebSocket registrations](../../custom_components/victron_charge_control/websocket_api.py) define the following commands under `victron_charge_control/`. Authorization belongs in the backend even when the card hides controls.

| Command | Contract |
| --- | --- |
| `gx_control_status` | Active admin or read access to all entities. The aggregate can include readings from disabled mirrors. A stalled five-second poll expires the previous result on a subsequent tick. |
| `solar_forecast` | Cached data with HA time zone and actual local-day bounds. Restricted readers need access to every discovered source. An unusable forecast carries no intervals and the card returns to Price. |
| `recording`, `recording_manage`, `recording_details` | Active admin only. Control and inspect the entry-owned recorder, page through rows and manage saved sessions. |
| `recording_chart`, `recording_point` | Active admin only. Request a bounded chart and resolve individual evidence separately. See [diagnostic architecture](../diagnostics/architecture.md). |

[Marker requests](../../custom_components/victron_charge_control/marker_api.py) use authenticated HA HTTP calls for private notes. [Downloads](../../frontend/src/recording-export.mjs) use `fetchWithAuth` on `/api/victron_charge_control/export`. Keep private details out of generic error banners.

[History](../domain/energy-accounting.md) uses HA's own `recorder/statistics_during_period` for the grid cost and revenue or import and export pair. It requests `change` and `sum`, retrying with `sum` only. Preserve the preceding baseline for deltas. Only the current request may retry or publish a result, even if an earlier refresh used the same range key.

## Verification

Pair [picker and partial failure tests](../../frontend/test/solar-card.test.mjs) with [service tests](../../tests/test_services.py). Check [GX outages and stale stop buttons](../../frontend/test/overview-card.test.mjs), [alias replacement](../../frontend/test/plan-performance.test.mjs) and [test_true_dst_day_bounds and restricted readers](../../tests/test_websocket_api.py) when changing a contract.
