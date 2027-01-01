# Dashboard card architecture

Read this when adding a view, tracking a stale render or investigating why a newly built card is missing. The [dashboard guide](../../docs/dashboard-card.md) describes the user-facing options.

## One card, five views

[VictronChargeControllerCard](../../frontend/src/victron-charge-controller-card.js) and its editor share a module. `setConfig` calls [normalizeView](../../frontend/src/view.mjs), which tolerates whitespace and case and falls back to Settings for old or unknown values. Keep the editor's `config-changed` event, routing in `render`, help topics and normalization in sync. All five views share the GX connection icon. Keep connection state separate from control blockers. A connected GX can have a latched stop. Keep the stop and cleanup indicators in the header even when GX status is collapsed.

| View | Where to change behavior | Boundary to preserve |
| --- | --- | --- |
| Settings | `_renderControlsView` and shared control helpers | Recheck availability in handlers and preserve drafts after failed saves. |
| Overview | `_renderOverviewView` and [GX evidence](../../frontend/src/gx-evidence.mjs) | Render the controller's calculation. A requested target, a measured wattage and a confirmed setting have different meanings. |
| Plan | `_renderPlanView`, automatic and fixed pages, [forecast helpers](../../frontend/src/solar-forecast.mjs) | Price and PV share period edits. Switching charts must cancel unfinished drags and close the picker. |
| History | `_renderHistoryView` and `_ensureCostStatsLoaded` | Bind replies to the selected statistics window and series. |
| Diagnostics | [DiagnosticsView](../../frontend/src/diagnostics.mjs), [RecordingChart](../../frontend/src/recording-chart.mjs) and [RecordingExport](../../frontend/src/recording-export.mjs) | Only instantiate the recording UI for active administrators viewing Diagnostics. |

For a Settings control start with `_renderToggle` or `_renderSlider`. Check
`SETTINGS_HELP` and `RELATIVE_SETTINGS_HELP`. The [Settings help tests](../../frontend/test/overview-card.test.mjs)
exercise examples with Relative mode both on and off and count reachable
topics. Update the count only after checking that the new topic opens.

Check the same tests through the visible Mode, Charge Allowed, Recalculation Hours and Plan help buttons. Keep [SOC Recovery](../domain/soc-recovery.md) in both scheduled modes and distinguish [fixed template edits](../domain/scheduling.md#preserve-the-base) from dated edits. The active template hint and Plan help both explain when applied hours change.

Overview uses `_renderHelpLabel` for the Grid Setpoint title. Right-align the current
target on the same line. The shared help dialog renders `_renderSetpoint`
with `details: true` from the latest sensor state so changing terms, limits
and missing data do not resize the card. Convert only the sensor state to
watts. The [calculation terms and feedback source](backend-interfaces.md#entity-reads-and-writes)
come from separate entities.

All five views use `_renderHeaderStatus` for the [read-only controller status](../../docs/dashboard-card.md#controller-status).
The title toggles `_folds.header` on this card. Keep Idle and Default in the
details and show active requests, recovery targets and reduced limits in
the collapsed header. Preserve Off from `_gxMessages` independently of Idle.
In the open details, use a dash for a missing or blocked value and keep the
other value visible.
On narrow cards, reserve space for long requests below the title when
needed. Keep the message, GX and Help icons centered on the title row.

Overview and Diagnostics use native `details` for GX status, Recent history and Saved recordings. Leave them closed by default. `willUpdate` captures the open state of each named section before a failed poll removes its contents. Restore only the selection when fresh evidence arrives. The [message](../../frontend/test/controller-messages.browser.html) and [chart](../../frontend/test/recording-chart.browser.html) fixtures check recovery.

The [controls fixture](../../frontend/test/dashboard-controls.browser.html) checks Overview header alignment across card widths, stable height across action changes, live calculation updates and focus on close. A Settings slider unlocks for one pointer gesture. Release without movement, cancellation, focus loss and changes to the underlying value or limits must discard the edit. Keyboard changes are previews until Enter. A failed price formula save retains the draft and an inline error, even after the header alert expires.

On the automatic Plan page, Price and PV forecast place one `_renderPlanLegendButton` in the Today row for both days. `_renderPlanLegendDialog` combines shared action markers with the current chart's threshold lines or PV estimates. Keep History's inline legend separate. The [Plan tests](../../frontend/test/solar-card.test.mjs) cover
`the Today row keeps the legend available when only tomorrow has prices`
and `PV view renders accessible forecasts on both days without prices or editable actions`.

## Controller messages

`_gxMessages` filters GX evidence through [the shared message and target lists](../../frontend/src/gx-evidence.mjs). `_headerState` adds card errors and sensor warnings. The message button and native dialog use the same current messages. Preserve both indicators for a stop with pending cleanup. A status refresh can remove the last message while the dialog is open. Keep the dialog open and return focus to Help if the trigger is gone on close. See the [message dialog browser test](../../frontend/test/controller-messages.browser.html) and [operator guide](../../docs/dashboard-card.md#controller-messages).

## Rendering and lifetime

The `hass` setter always keeps the latest object. Plan avoids redrawing large charts for unrelated entity updates by comparing matching entity identities and HA context. New dependencies outside this snapshot need explicit invalidation. Retain the minute refresh for current period boundaries and the independent pending-edit expiry so neither depends on another state push.

Home Assistant can remove and reinsert the same card. Close the native
Plan legend and controller messages on disconnect. A removed open legend
can otherwise return as a nonmodal dialog and reject `showModal()`.
Use `_closeHelp(false)` to clear the help topic, trigger and key listener
without moving focus. The [controls fixture](../../frontend/test/dashboard-controls.browser.html)
uses `reconnect` while Grid Setpoint help or either Plan legend is open.
Check that the reopened dialog receives focus and that dismissing it
returns focus to the current button. A disconnected Plan resets to Price. When prices are missing,
reselect PV forecast to see the legend again.

Pair work started by `connectedCallback`, `updated` and visibility changes with cleanup in `disconnectedCallback`. [WebSocketPoller](../../frontend/src/websocket-poller.mjs) invalidates earlier requests by generation on refresh or cancellation. Hidden cards must drop stale control evidence. Forecast polling belongs to the automatic Plan page, while GX status spans all views. See [backend interfaces](backend-interfaces.md) for what each request can prove.

## Build and registration

Edit the sources under [frontend/src](../../frontend/src/). [Rollup](../../frontend/rollup.config.mjs) takes the displayed version from the [integration manifest](../../custom_components/victron_charge_control/manifest.json) and writes the tracked [ES module](../../custom_components/victron_charge_control/static/victron-charge-controller-card.js). Include the production build with source changes. Watch mode enables source maps and skips minification.

[Integration registration](../../custom_components/victron_charge_control/__init__.py) serves the file and adds a content-versioned URL to HA. If the file loads but Lovelace cannot find the element, inspect `registerCard` before changing the URL. HA can replace the custom element registry during startup. The card waits for the HA root and re-reads the current registry before defining the elements.

## Verification

Run `npm test` and `npm run build` from [frontend](../../frontend/package.json). The Node suite covers [view fallback](../../frontend/test/view.test.mjs), [routing and controls](../../frontend/test/overview-card.test.mjs) and [render scheduling](../../frontend/test/plan-performance.test.mjs). The [threshold drag](../../frontend/test/threshold-drag.browser.html) and [chart](../../frontend/test/recording-chart.browser.html) browser fixtures are separate from that suite. For loading issues check [test_url_changes_when_card_content_changes](../../tests/test_card_registration.py) and the missing-file path.
