import { LitElement, html, svg, css, nothing } from 'lit';
import { live } from 'lit/directives/live.js';
import { CARD_VERSION } from 'virtual:integration-version';
import { GX_TARGETS, GX_CAPABILITIES, GX_COMMAND_STATES, gxMessage, gxUnavailable, gxState } from './gx-evidence.mjs';
import { DiagnosticsView } from './diagnostics.mjs';
import { normalizeView } from './view.mjs';
import { WebSocketPoller } from './websocket-poller.mjs';
import { ForecastPoller, buildForecastCharts, forecastAreas, forecastTime, normalizePlan } from './solar-forecast.mjs';

// ────────────────────────────────────────────────────────────
// Constants
// ────────────────────────────────────────────────────────────

const CARD_TAG = 'victron-charge-controller-card';
const EDITOR_TAG = 'victron-charge-controller-card-editor';
const DEFAULT_PREFIX = 'victron_charge_control';
const DECIMAL_COMMA = /^[+-]?(?:\d+,\d*|,\d+)$/;

const CONTROL_MODES = ['off', 'auto', 'manual', 'force_charge', 'force_discharge'];

const MODE_META = {
  off:              { icon: 'mdi:power-off',                   label: 'Off' },
  auto:             { icon: 'mdi:auto-fix',                    label: 'Auto' },
  manual:           { icon: 'mdi:hand-back-right',             label: 'Manual' },
  force_charge:     { icon: 'mdi:battery-charging-high',       label: 'Force Charge' },
  force_discharge:  { icon: 'mdi:battery-arrow-down-outline',  label: 'Force Discharge' },
};

const ACTION_META = {
  unavailable: { label: 'Action unavailable' },
  blocked:     { label: 'Action blocked' },
  idle:      { label: 'Idle' },
  charge:    { icon: 'mdi:battery-charging',     label: 'Charging' },
  pv_charge: { icon: 'mdi:solar-power-variant',  label: 'PV Charging' },
  discharge: { icon: 'mdi:battery-arrow-down',   label: 'Discharging' },
};

const RECOVERY_PAUSE_REASONS = new Map([
  ['gx_minimum_unavailable', 'GX minimum SOC unavailable'],
  ['battery_soc_unavailable', 'battery SOC unavailable'],
  ['import_limit_reached', 'grid import limit reached'],
  ['grid_meter_unavailable', 'grid meter unavailable'],
]);

const FEED_IN_META = {
  'Price unavailable': { label: 'Price unavailable' },
  unavailable: { label: 'Feed-in unavailable' },
  default: { label: 'Default' },
  reduced: { label: 'Reduced' },
};

const WATTS_PER_UNIT = { mW: 0.001, W: 1, kW: 1000, MW: 1e6, GW: 1e9, TW: 1e12 };
const isNumericState = value => typeof value === 'string' && value.trim() !== '' && Number.isFinite(Number(value));
const gxAge = seconds => Number.isFinite(seconds) ? `${Math.max(0, Math.floor(seconds))} s` : null;
function gxFirstModeBlocked(status) {
  return !!(status.requires_manual_activation || status.resume_mode) && status.required_unavailable?.length > 0;
}

function gxTarget(key, value) {
  if (!Number.isFinite(value)) return '—';
  if (key === 'dc_pv') return value === 1 ? 'On' : 'Off';
  if (key === 'feed_in' && value === -1) return 'Unlimited';
  if (key === 'hold' && value === -1) return 'Released';
  return `${value} W`;
}

const SOC_RECOVERY_HELP = 'With SOC Recovery enabled in Auto or Manual and Charge Allowed on, the controller can request grid charging outside a Charge slot, even during Discharge. With a configured GX minimum of 20% and the default offsets, recovery starts at 18% or below and targets 21%, capped by Max SOC.';
const FIXED_PLAN_HELP = 'Editing this template leaves the applied hours in place until the plan is reapplied. Check the Auto tab for the current schedule.';
const RESUME_AUTO_HELP = 'Resume previous Auto keeps your saved plan, including edits or an empty schedule. A pending tariff change can trigger a new plan. Selecting Auto recalculates from available prices.';
const REPLAN_HOURS_HELP = [
  'Under Replan Hours, the default for Recalculation Hours is 18:00 in the Home Assistant time zone. Remove all hours to disable timed updates.',
  'At each selected hour, Auto recalculates from available prices. Manual clears regular Charge and Discharge slots, keeps unexpired manual PV Charge slots and reapplies the active fixed plan.',
];

const HELP_TEXT = {
  diagnostics: [
    { heading: 'Timed recordings', items: [
      'Administrators share one recorder per integration. Duration and profile changes apply to the next recording.',
      'Home Assistant keeps recording when you close the dashboard, switch to Off or lose the GX connection. Stop & Save finishes early.',
      'Expand Saved recordings and choose Inspect, then Charts & findings to review a recording. The shared UTC cursor avoids ambiguous local times.',
      'Set start and Set end narrow the timeline at the cursor. Export this range opens a fresh Support preview form.',
      'Charts preserve extremes. A dash means a signal is unavailable. A marker count groups nearby events of one kind. Use Previous row and Next row for the originals.',
      'Samples include unavailable readings. A gap means rows or events were lost. Positive grid and battery power mean import and charging respectively.',
    ] },
  ],
  overview: [
    { heading: 'Mode and permissions', items: [
      'Select Off, Auto, Manual, Force Charge or Force Discharge. The question mark beside Mode explains each mode.',
      'Charge Allowed and Discharge Allowed govern scheduled grid charging and discharging in Auto and Manual. You can change either switch during a Force mode, and its latest value applies when you return to Auto or Manual. Click a switch name for details.',
      SOC_RECOVERY_HELP,
      'Use Settings to adjust powers, battery limits, price thresholds and schedules.',
    ] },
    { heading: 'Grid setpoint calculation', items: [
      'Grid Setpoint shows the current target after limits. Select the underlined title to see how the controller calculated it.',
    ] },
  ],
  settings: [
    { heading: 'Find help', items: [
      'Click any underlined setting name to read what it does and see an example. The question marks beside Mode and the schedule buttons explain those choices.',
      'Example: click Relative beside the switch to learn how a price difference changes the times Auto selects.',
    ] },
    { heading: 'Change a setting', items: [
      'Press and hold a slider knob to unlock it, then move it and release to save. With the keyboard, use the arrows to preview, Enter to save or Escape to cancel. Its help dialog shows the smallest value, largest value and step size.',
      'Example: Charge Duration moves in 0.25-hour steps. A value of 1.5 h means 1 hour and 30 minutes.',
      'Use Import price formula and Export price formula to set tariffs in ct/kWh. Clear a field to use that direction’s sensor price. Press Enter or leave the field to save.',
      'Choose a mode to decide when the controller runs. Auto chooses times by price and Manual follows your choices in the Plan card. Both use the permission switches for scheduled Charge and Discharge. Battery level limits apply in every active mode.',
    ] },
    { heading: 'Understand the numbers', items: [
      'SOC means battery level: 50% is half full. PV means solar power. W and kW measure power; 1000 W is 1 kW. Prices are in cents per kilowatt-hour, written ct/kWh.',
      'For grid power targets, positive numbers mean import and negative numbers mean export. Example: −1000 W asks to send 1 kW to the grid. A target is what the controller asks for; actual power can differ.',
    ] },
    { heading: 'Choose daily hours', items: [
      'Click an hour to select it, or click it again to remove it. These choices repeat each day in the Home Assistant time zone.',
      'Example: selecting 18 under blocked Charging hours stops Auto from choosing grid charging between 18:00 and 19:00. A manual choice, fixed plan or Force Charge can still use that hour.',
      ...REPLAN_HOURS_HELP,
    ] },
  ],
  plan: [
    { heading: 'Reading the chart',
      items: [
        'Select Legend at the right of Today to see the colors, patterns and lines for both days.',
        'With a price formula configured, Price shows aligned Import · Charging and Export · Discharging plots for each day. Each direction uses its own ct/kWh scale across both days and highlights its matching scheduled actions. Without a formula, all actions appear on one price plot.',
        'Hover, tap or keyboard-focus a time slot to see interval prices. In the two-plot view either plot shows both directional prices and the planned action. The full day fits the card width. Hour blocks contain one hourly bar or four separate 15-minute columns.',
        'Times use the Home Assistant time zone; tooltip and picker UTC offsets distinguish repeated times when daylight saving ends.',
      ] },
    { heading: 'Price cutoffs', items: [
      'With Relative Auto Mode off (the default), lines show the absolute price thresholds. With it on, Charge cutoff = maximum reference price minus Charge Price Delta; Discharge cutoff = minimum reference price plus Discharge Price Delta. Deltas are signed ct/kWh. Charge and Discharge Durations limit the selected periods; charging wins overlaps. Permissions and SOC protection still apply.',
      'Both days use the same current/future reference prices from Charge Plan, including tomorrow or later and prices excluded by blocks or PV Charge. Prices set the padded scale for each plot across both days. A cutoff line appears anywhere within those limits, including at the endpoints. Hold a cutoff line to drag it. In relative mode this edits the corresponding delta.',
      'Lines reflect current selection cutoffs. Reference prices can refresh without changing the saved schedule. In Auto, Recalculate, Recalculation Hours and changes to Relative Auto Mode use the available prices. Restoring the switch after restart preserves the schedule.',
    ] },
    { heading: 'PV forecast requirements',
      items: [
        'Install and configure the Solcast PV Solar Forecast integration in Home Assistant with your Solcast API key and rooftop sites. It must be loaded and have downloaded forecast data.',
        'In Settings > Devices & services > Victron Charge Control > Configure, enable Use Solcast forecast (enabled by default). Solcast is discovered automatically; no API key or forecast entity selection is needed in Victron Charge Control, and detailed forecast attributes can stay disabled.',
        'The forecast must cover now through the end of tomorrow, and its source update must be no more than 36 hours old. If the toggle is disabled, read the message below it and check Solar Forecast Status in the integration diagnostics. Check Solcast configuration and updates if data is missing or stale.',
      ] },
    { heading: 'Using the PV forecast view',
      items: [
        'On the automatic Plan page, use the Price / PV forecast toggle below Charge Allowed and Discharge Allowed to switch views. Today and Tomorrow use the Home Assistant time zone.',
        'The light-yellow area shows the central Solcast estimate (pv_estimate). The yellow area shows the lower, 10th-percentile estimate (pv_estimate10), not 10% of the central value. Both show power in kW on the right axis; the areas overlap and are not added together.',
        'Price interval bars show all scheduled actions, with blocked-hour hatching and muted past hours. The current price period has a dashed outline and highlighted label. Bars and forecast curves share the same zero line, with negative prices below it. Price thresholds are shown only in Price view.',
        'Each title shows PV 10% and PV energy in kWh, calculated from the available forecast intervals for that day. These are forecast totals, not measured production; missing intervals are not counted as zero. A missing day or missing lower estimates is shown as unavailable.',
        'Hover, tap or keyboard-focus a time slot to see its time, price and PV estimates in the top-left tooltip. Half-hour forecasts are preserved, and missing values remain gaps. Prices can be unavailable while the PV forecast is still shown.',
        'Right-click or hold a current or future priced period to change its action, or focus its time slot and press Enter or Space. Periods without prices are read-only. The view returns to Price if the forecast becomes unusable. Switching views does not enable PV charging or alter charging permissions.',
        'Forecast data is read from the integration cache every minute while this page is open. This does not request a Solcast refresh or change the charging schedule.',
      ] },
    { heading: 'Charging modes',
      items: [
        [
          { text: 'Charge', bold: true },
          { text: ' requests grid import at Charge Power. With Battery Power Control active, Charge Power targets battery charging watts. In Auto and Manual, scheduled Charge needs Charge Allowed. Max SOC and SOC Hysteresis also apply to forced charging.' },
        ],
        SOC_RECOVERY_HELP,
        [
          { text: 'Discharge', bold: true },
          { text: ' exports battery power plus the optional 15-minute averaged solar surplus until Min SOC is reached. With Battery Power Control active during full discharge, Discharge Power targets battery watts and feedback replaces solar-surplus and Grid Consumer offsets. At Min SOC it switches to surplus-only export; at Min SOC minus SOC Hysteresis (at least 0%) it stops and applies the Idle Setpoint without the action confirmation delay. Surplus-only resumes at Min SOC, and full discharge resumes strictly above Min SOC plus SOC Hysteresis. Averaged surplus can exceed available solar power and temporarily draw from the battery. After restart, discharge starts stopped below Min SOC, surplus-only through the upper threshold, and full above it. Without a surplus sensor, discharge stops at Min SOC and resumes above the upper threshold. With zero hysteresis, discharge stops at or below Min SOC and runs at full power above it. Stopping does not disable other battery flows managed by Victron.' },
        ],
        [
          { text: 'PV Charge', bold: true },
          { text: ' charges the battery from solar surplus; an enabled Grid Consumer offset can also request grid import. It runs independently of the Charge Allowed switch and of blocked charging hours, and requires the optional solar surplus sensor to be configured.' },
        ],
        [
          { text: 'PV Charging Battery Share', bold: true },
          { text: ' (Settings card) splits the surplus between the battery and grid export during PV charge hours.' },
        ],
        'In Auto and Manual, when no slot or recovery calls for action, the controller uses Idle Setpoint, normally 0 W. Grid Consumer can add the load left after solar surplus.',
      ] },
    { heading: 'Override price intervals',
      items: [
        [
          { text: 'Tap an hour', bold: true },
          { text: ' in Price or PV forecast to show its information. Press and hold or right-click to open the action picker. Keyboard users can focus an hour and press Enter or Space.' },
        ],
        'All available intervals in that hour start selected. Deselect any quarters, then choose Idle, Charge, Discharge or PV Charge to override only the selection. Past intervals and missing prices are disabled. Hourly feeds retain one whole-hour choice.',
        'An edit for one date changes the selected intervals immediately, even during a fixed hour. It leaves the template unchanged. Applying the fixed plan again can override your edit.',
      ] },
    { heading: 'Recurring blocks',
      items: [
        'Daily blocks in Settings limit what Auto selects by price. An explicit slot, a fixed plan or a Force mode can still use a blocked hour.',
      ] },
    { heading: 'Fixed plans',
      items: [
        'Open a saved tab or press + and choose daily hours. Press Inactive to apply the plan to today and tomorrow. Its hours replace overlapping choices. Only one plan can be active.',
        FIXED_PLAN_HELP,
        'In Auto, Recalculate rebuilds the schedule from available prices and reapplies the plan. In Manual, deactivate and reactivate it to apply edits before the next timed update.',
        'Press Active to deactivate the plan. This reveals the underlying schedule. In Auto, the controller can then recalculate from available prices.',
        ...REPLAN_HOURS_HELP,
      ] },
  ],
  history: [
    { heading: 'What it shows',
      items: [
        'Aggregated cost and energy statistics for the selected period.',
        'Import cost uses the Import price formula and export revenue uses the Export price formula. A blank formula uses that direction’s sensor price. Rate changes apply going forward.',
      ] },
    { heading: 'Navigation',
      items: [
        'Switch period with Day / Week / Month / Year.',
        'Use the arrow buttons to step through time.',
      ] },
  ],
};

const FEED_IN_OFF_HELP = 'Turning Feed-in Control off stops price-based changes. A reduced limit of 0 W can remain on the GX. In Overview, open GX status and check the Observed value for Maximum feed-in.';

// Settings help uses UI entity keys, with separate topics for the two Auto modes.
// Numeric limits are read from the same live entity attributes as the sliders.
const SETTINGS_HELP = {
  target_setpoint: [
    'Positive values request grid import and negative values request export. Actual grid power can differ.',
    'If a limit changes the target, the original value appears in parentheses.',
  ],
  price_formulas: [
    'Import and Export price formulas set the effective prices in ct/kWh for planning and History. Feed-in control uses the effective export price.',
    'Use price for the market price. For example, (price + 10) * 1.21 adds a fee and tax. Use +, -, *, / and parentheses.',
    'Enter a number such as 25 for a fixed rate, 0 for a free rate, or clear the field to use the market price for that direction.',
  ],
  control_mode: [
    { heading: 'Off', items: [
      'Stops refreshing active GX targets. Monitoring and planning continue. Victron can still use the battery.',
      'Example: after a safety stop, resolve the fault and wait for cleanup. An administrator can then choose Clear stop to Off. Select a mode separately to restart control.',
      'After migration, an administrator can resume the previous mode once. Force modes require confirmation to resume.',
      RESUME_AUTO_HELP,
    ] },
    { heading: 'Auto', items: ['Chooses charging and discharging times from the available electricity prices. Absolute mode uses fixed price limits; Relative mode uses price differences. Both use Charge and Discharge Durations.', 'Example: set Charge Price Threshold to 10 ct/kWh and Charge Duration to 2 h. Auto chooses up to 2 hours of the cheapest available times at 10 ct/kWh or less.', 'Blocked hours are skipped. Your fixed plan or changes in the Plan card can replace the automatic choices. Charge Allowed, Discharge Allowed and battery level limits still apply.'] },
    { heading: 'Manual', items: [
      'Follows the saved schedule, including your choices in the Plan card and any active fixed plan.',
      'Example: choose Charge from 01:00 to 02:00 in the Plan card. Manual follows that choice if charging is allowed and the battery is below its limit.',
    ] },
    { heading: 'Daily updates', items: REPLAN_HOURS_HELP },
    { heading: 'Protective charging', items: [SOC_RECOVERY_HELP] },
    { heading: 'Force Charge', items: ['Requests charging now at Charge Power, even with Charge Allowed off.', 'Example: use this when you want to charge before a trip, even if the current hour is blocked for automatic charging.', 'Max SOC, SOC Hysteresis and grid power limits still apply. Force Charge stays selected until you change the mode or the safety watchdog switches to Off because required battery SOC or grid setpoint data is missing or invalid.'] },
    { heading: 'Force Discharge', items: ['Requests discharging now, even with Discharge Allowed off.', 'Example: use this to request discharge during an hour that Auto did not select.', 'Min SOC, SOC Hysteresis and export limits still apply. At Min SOC, only spare solar power may be exported if a solar surplus sensor is configured. Force Discharge stays selected until you change the mode or the safety watchdog switches to Off because required battery SOC or grid setpoint data is missing or invalid.'] },
  ],
  absolute_auto_mode: [
    'Absolute is the default Auto setting, with the switch to the left. You set fixed price limits and how much time Auto may choose for charging and discharging.',
    'Example: set Charge Price Threshold to 10 ct/kWh and Charge Duration to 2 h. Auto chooses up to 2 hours of the cheapest available periods at 10 ct/kWh or less. A price of exactly 10 is included.',
    'For discharge, Auto chooses the highest prices at or above Discharge Price Threshold, up to Discharge Duration. Example: a threshold of 20 ct/kWh and duration of 1 h allows up to 1 hour at 20 ct/kWh or more.',
    'Auto uses available prices from now onward, which can include more than one day. It selects whole price periods without going over each duration. A duration of 0 h selects no periods for that action. If both rules select the same period, discharge wins.',
    'Blocked hours and PV Charge periods are skipped. Your fixed plan and choices in the Plan card can replace automatic choices. Charge Allowed, Discharge Allowed and battery level limits still apply.',
    'Charge and Discharge Durations also apply in Relative mode. The saved price values now mean fixed limits, so check them after switching. Changing the switch rebuilds the schedule only in Auto. After a restart, the saved mode and schedule return without rebuilding the schedule.',
  ],
  relative_auto_mode: [
    'Relative is the Auto setting with the switch to the right. It compares each price with the highest and lowest available prices. You set a price delta, meaning a price difference in ct/kWh, instead of a fixed price limit.',
    'Example: the highest price is 30 ct/kWh and Charge Price Delta is 10. Auto can charge at 20 ct/kWh or less: 30 − 10 = 20. If the lowest price is 5 and Discharge Price Delta is 10, it can discharge at 15 or more: 5 + 10 = 15.',
    'Relative mode uses all available prices from now onward, including tomorrow or later. It finds the highest and lowest prices before skipping blocked hours and PV Charge times. Auto chooses the cheapest qualifying charge periods and most expensive qualifying discharge periods up to their separate durations. If both select a period, charging wins and discharge does not refill that time.',
    'A delta can be zero or negative. With a highest price of 30, a charge delta of −5 allows prices up to 35. The same saved price values are used in both modes, so check them after switching.',
    'Example: with Charge Duration at 1 h, up to four qualifying 15-minute periods can be selected; 0 h selects none. Whole price periods are never split to fit. Permission switches, battery level limits, blocked hours, PV Charge times and your fixed plan still matter.',
    'You can change this switch in any mode, but it only rebuilds the schedule in Auto. After a restart, the saved mode and schedule return without rebuilding the schedule. New prices can move the chart lines without changing the plan. Use Recalculate, Recalculation Hours or an Auto setting change to rebuild it.',
  ],
  grid_consumer: [
    'Adds power for a measured load, such as an EV charger, to the grid power target. Spare solar power is used first; only the part not covered by solar is added.',
    'Example: your EV uses 3000 W and there is 2000 W of spare solar power. The controller adds 1000 W to the grid target. Without spare solar, it adds all 3000 W. A 3000 W charge target would then become 6000 W, or 5000 W if Max Grid Setpoint is 5000 W.',
    'It works in Auto, Manual, Force Charge and Force Discharge, including times when the action is Idle or PV Charge. Off stops requesting this extra power. Grid and reduced feed-in limits still apply. Active Battery Power Control already accounts for this load, so the extra power is not added twice.',
    'This does not guarantee that the load uses only grid or solar power. The battery can still discharge. For example, a −2000 W discharge target plus a 3000 W load gives a +1000 W grid target before limits.',
    'Choose Grid consumer power sensor in Settings → Devices & services → Victron Charge Control → Configure. It must measure a load already included in the consumption measured by your Victron system, in W or kW. For several loads, use one sensor that adds their power together. The switch starts off and keeps your choice after a restart.',
    'After the first change, the controller waits 5 seconds and then uses the latest readings. More changes do not restart that wait. This also applies when enabling the switch, restarting or recovering from missing data. Very small target changes can still be ignored by the normal power-change limit.',
    'Turning this switch off, choosing Off mode or losing the load reading removes the extra power without the 5-second wait. A missing load reading adds nothing; a missing solar reading means the full load is added. You can still turn the switch off when its sensor is unavailable.',
  ],
  battery_power_control: [
    'Uses the measured battery power to adjust the grid target. Charge Power becomes the power you want going into the battery. Discharge Power becomes the power you want coming out of it. It also works in Force modes.',
    'Example: Charge Power is 3000 W, the grid target is 3000 W, but only 2000 W reaches the battery. The controller asks for 1000 W more from the grid, making the new target 4000 W. Grid and device limits can reduce that request.',
    'The controller reads battery power directly from the GX in watts, positive when charging and negative when discharging. You can rename or disable the Home Assistant sensor without affecting feedback. The switch starts off and keeps your choice after a restart.',
    'Select GX grid power or an external meter measuring net power across all controlled phases to use paired feedback in Force Charge and full Force Discharge. With Measured Grid Import Limit on, scheduled charging and SOC recovery also use paired feedback. Import is positive and export is negative. With this meter the grid target is measured grid power plus desired battery power minus measured battery power. The grid and battery report timestamps must be at most 12 seconds apart.',
    'Household loads and solar power are already included in the measured result. While this control is active, it replaces the separate solar surplus and Grid Consumer adjustments. PV Charge, solar-only discharge near Min SOC, Idle and Off keep their usual behavior.',
    'Battery feedback starts when settled readings are ready. It uses each new reading once and waits 5 seconds after changing the grid target before adjusting again. If a reading is invalid, unavailable or older than 120 seconds, battery feedback falls back. With Measured Grid Import Limit on, the grid meter continues to limit charging while battery feedback is unavailable. Grid charging pauses if the meter is unavailable.',
    'Use a sensor that updates promptly. A sensor that repeatedly sends an old measurement can look fresh. Delayed readings can make the requested power rise and fall repeatedly. You can turn the switch off during a sensor outage. Battery level limits, grid limits and reduced feed-in limits still apply; the battery may not reach the requested power.',
  ],
  charge_allowed: [
    'Allows scheduled grid charging in Auto and Manual. You can change it in any mode, and Force Charge works with it off.',
    SOC_RECOVERY_HELP,
    'Example: turn Charge Allowed off while Force Charge is running. Forced charging continues as long as battery limits allow it. If you switch back to Manual during a planned 02:00 Charge period, the controller skips that period while Charge Allowed is off.',
    'PV Charge can still use spare solar power, and Grid Consumer can still request grid import during Idle or PV Charge. Max SOC still limits both grid charging and PV Charge.',
  ],
  discharge_allowed: [
    'Allows scheduled discharge in Auto and Manual, including solar-only export near Min SOC during a Discharge period. You can change it in any mode, and Force Discharge works with it off.',
    'SOC Recovery can take priority over a Discharge slot when Charge Allowed is on. See Mode for the start and target levels.',
    'Example: turn Discharge Allowed off while Force Discharge is running. Forced discharge continues as long as battery limits allow it. If you switch back to Auto during a planned 18:00 Discharge period, the controller skips that period while Discharge Allowed is off.',
    'Export during PV Charge and battery use controlled separately by Victron operate independently of this switch.',
  ],
  disable_discharge: [
    'Uses the GX maximum discharge power override to stop battery discharge during regular Charge periods and Force Charge. The controller writes a limit of 0 W every 5 seconds. PV Charge is not included.',
    'Example: 01:00–02:00 is a Charge period. The 0 W discharge limit stays in place for that period even if the battery reaches Max SOC, Charge Power is 0 W or Charge Allowed is off.',
    'When the charging period ends, you turn this switch off, you choose Off mode, or the watchdog safety check stops control, the controller requests release by writing −1 W, meaning unlimited, when it can safely do so. It does not put back the previous limit.',
    'This switch starts off and keeps your choice after a restart. The GX must support the temporary override. You can turn the switch off during an outage.',
    'Failed writes are logged and retried when safe. If another controller may be active, check Home Assistant Repairs. An unfinished release is remembered after a restart or configuration change. A normal shutdown tries to release the limit. A crash or outage can leave the 0 W limit on the device until communication returns and the release succeeds.',
  ],
  charge_power: [
    'Sets the grid import target during Charge, in watts. With Battery Power Control active, it sets the desired battery charging power instead. 1000 W is 1 kW.',
    'Example: without Battery Power Control or Grid Consumer, a 3000 W setting requests 3000 W from the grid. If your home uses 1000 W and there is no solar power, about 2000 W may be left for the battery.',
    'With Battery Power Control, a 3000 W setting asks for 3000 W into the battery and adjusts the grid request to try to reach it. If battery readings fail, normal grid control returns. Max Grid Setpoint and device limits can reduce power. Battery level limits apply to all charging requests, and scheduled grid charging requires Charge Allowed.',
  ],
  discharge_power: [
    'Sets the battery part of the discharge request, in watts. Normally, the controller adds spare solar power, averaged over 15 minutes, to work out the requested grid export.',
    'Example: Discharge Power is 2000 W and average spare solar power is 1000 W. The controller requests 3000 W of export, shown as a −3000 W grid target, before other adjustments and limits.',
    'With Battery Power Control active, 2000 W means the desired power coming out of the battery. Battery readings replace the separate solar and Grid Consumer adjustments. If readings fail, normal grid control returns.',
    'Min Grid Setpoint and Reduced Max Feed-in can limit export. At Min SOC, the battery part of the request is removed and only spare solar power may be exported. Without a solar surplus sensor, discharge stops at Min SOC. Battery Power Control does not change this solar-only behavior.',
  ],
  pv_charging_battery_share: [
    'Chooses how much spare solar power to keep for the battery during a PV Charge period. At 0%, the target exports the average spare solar power. At 100%, it uses Idle Setpoint, normally 0 W, to keep the power for the battery.',
    'Example: with 2000 W of average spare solar power, Idle Setpoint at 0 W and no Grid Consumer adjustment, 50% requests 1000 W of export and leaves about 1000 W for charging.',
    'You need a solar surplus sensor and a PV Charge period in the plan. This setting works even with Charge Allowed off or the hour blocked for grid charging. Max SOC and grid/export limits still apply. A different Idle Setpoint changes the split; actual battery power also depends on your system.',
  ],
  min_soc: [
    'SOC means battery level, as a percentage. Min SOC is where the controller stops requesting full battery discharge. With a solar surplus sensor, it can continue exporting spare solar power.',
    'Example: Min SOC is 20% and SOC Hysteresis is 2 percentage points. Full discharge changes to solar-only export at 20%. That export stops at 18% and can return at 20%. Full discharge can return only above 22%, not at 22%.',
    'Without a solar surplus sensor, discharge stops at 20% and can return only above 22% in this example. With a zero buffer, discharge stops at or below Min SOC and can run fully above it. The lower stop level is never below 0%.',
    'Spare solar power uses a 15-minute average. If sunlight drops, the battery may briefly supply some of that export. Stopping means using Idle Setpoint; it does not stop battery use controlled separately by Victron. See SOC Hysteresis for behavior after a restart.',
  ],
  max_soc: [
    'SOC means battery level, as a percentage. At Max SOC or above, the controller stops requesting grid charging and PV Charge and uses Idle Setpoint instead. This also applies to Force Charge.',
    'Example: Max SOC is 90% and SOC Hysteresis is 2 percentage points. Charging stops at 90%. It can start again only below 88%, not at 88%.',
    'Other charging controlled by Victron can still happen. This setting limits this controller’s requests; it is not a guaranteed maximum battery level.',
  ],
  soc_hysteresis: [
    'Adds a buffer around the battery level limits so charging and discharging do not keep switching on and off. The value is in percentage points of battery level.',
    'Example: Max SOC is 90% and the buffer is 2. Charging stops at 90% and can restart only below 88%. With Min SOC at 20%, full discharge changes to solar-only export at 20% and can restart only above 22%.',
    'With a solar surplus sensor, solar-only export stops at Min SOC minus the buffer, never below 0%. It can restart at Min SOC. In the example, it stops at 18% and restarts at 20%. Without that sensor, discharge stops at 20% and waits until the level is above 22%.',
    'After a restart, discharge starts stopped below Min SOC. With a solar surplus sensor, it starts in solar-only mode from Min SOC through Min SOC plus the buffer, including the upper value. Full discharge starts only above that upper value. Without the sensor, it stays stopped until above the upper value.',
    'With a buffer of 0, discharge stops at or below Min SOC and can run fully above it. Charging stops at Max SOC and can restart below Max SOC. These SOC rules apply to both scheduled and forced actions.',
  ],
  idle_setpoint: [
    'Sets the permanent GX fallback and the target when an active mode is Idle, for example outside planned times or at a battery level limit. Positive watts mean grid import and negative watts mean export. Zero aims for no net grid flow.',
    'Example: 100 W asks to import 100 W from the grid while Idle. A value of −100 W asks to export 100 W. This does not disconnect the battery.',
    'In active modes, Grid Consumer can add power for a load, and Min / Max Grid Setpoint limit the result. It is also the target used at 100% PV Charging Battery Share, so changing it affects PV Charge.',
  ],
  min_grid_setpoint: [
    'Sets the lowest grid power target during active control. A negative number allows export. A more negative number allows more export.',
    'Example: −3000 W allows a target of up to 3000 W of export. A request for −4000 W is limited to −3000 W. Setting 0 W prevents this controller from requesting a negative grid target.',
    'Reduced Max Feed-in can further limit export during reduced feed-in. This is a limit on the requested target, not a guarantee of the power measured at the grid.',
  ],
  max_grid_setpoint: [
    'Sets the highest grid power target during active control. A positive number allows import. This limit also applies during Idle and PV Charge in active modes.',
    'Example: Charge Power requests 5000 W, but Max Grid Setpoint is 3000 W. The grid target is limited to 3000 W, even if Grid Consumer asks for more.',
    'The controller keeps active targets between Min and Max Grid Setpoint. Actual grid power also depends on the Victron system, solar power and household loads.',
  ],
  measured_grid_import_limit: [
    'The controller reads your grid meter. When your home uses more power, the controller can slow down or pause battery charging.',
    'Choose a GX meter, the GX phase readings or an external Home Assistant sensor as the grid power source. Use Reconfigure to change this selection. Set Max Grid Setpoint to the most power you want to take from the grid, then turn on this switch.',
    'For example, if the limit is 5000 W and your home uses 4000 W from the grid, that leaves up to 1000 W for the battery.',
    'This works during scheduled charging, Force Charge and SOC recovery (when the battery level is too low).',
    'Grid charging pauses if the reading is missing, invalid or more than 2 minutes old. When using GX phase readings, every selected phase must report.',
    'Your home can still draw more than the limit if appliances use more power or the inverter needs time to respond.',
  ],
  cheapest_hours_auto_charge: [
    'In Absolute mode, sets the total time Auto may choose for grid charging. It chooses the cheapest available periods at or below Charge Price Threshold, from now onward. Those periods can be on different days.',
    'Example: 1 h can select four 15-minute periods. A setting of 0.25 h means 15 minutes. If your price feed has only whole-hour periods, 0.25 h cannot select any of them. The controller never splits a price period to fit.',
    'A value of 0 h selects no automatic grid charging. Blocked charging hours and PV Charge periods are skipped. In Absolute mode, discharge wins if both rules select the same period, so the final charging time may be shorter. Changing this setting in Auto rebuilds the schedule.',
  ],
  expensive_hours_auto_discharge: [
    'In Absolute mode, sets the total time Auto may choose for discharging. It chooses the most expensive available periods at or above Discharge Price Threshold, from now onward. Those periods can be on different days.',
    'Example: 1.5 h can select six 15-minute periods. With whole-hour prices, it can select only one hour, because it never splits a price period to fit the remaining 30 minutes.',
    'A value of 0 h selects no automatic discharge. Blocked discharging hours and PV Charge periods are skipped. Changing this setting in Auto rebuilds the schedule. Discharge Allowed and battery level limits still decide whether discharge can run.',
  ],
  charge_price_threshold: [
    'In Absolute mode, sets the highest import price Auto may choose for grid charging, in cents per kWh (ct/kWh). A price exactly at the limit is included.',
    'Example: at 10 ct/kWh, prices of 8 and 10 can be selected; 12 cannot. Auto picks the cheapest matching periods, up to Charge Duration. Raising this limit allows more periods to match.',
    'Changing it in Auto rebuilds the schedule. Force Charge and times you choose manually or through a fixed plan do not use this price test. The comparison includes your configured import price formula.',
  ],
  discharge_price_threshold: [
    'In Absolute mode, sets the lowest export price Auto may choose for discharge, in cents per kWh (ct/kWh). A price exactly at the limit is included.',
    'Example: at 20 ct/kWh, prices of 20 and 25 can be selected; 18 cannot. Auto picks the highest matching prices, up to Discharge Duration. Raising this limit makes fewer periods match.',
    'Changing it in Auto rebuilds the schedule. This threshold applies when Auto chooses discharge periods by price. Scheduled discharge requires Discharge Allowed, and battery level limits apply in all modes.',
  ],
  grid_feed_in_control: [
    'Changes the GX export limit based on the effective export price. Below Price Threshold it uses Reduced Max Feed-in. At the threshold or above, it uses Default Max Feed-in.',
    'Example: set Price Threshold to 0 ct/kWh, Default Max Feed-in to 5000 W and Reduced Max Feed-in to 0 W. A price of −1 uses the 0 W limit. A price of exactly 0 uses the 5000 W limit.',
    'During reduced feed-in, this also limits the controller’s Discharge and PV Charge export targets, and export requested by active Battery Power Control.',
    'Price unavailable means the last confirmed restriction and any tighter GX limit still apply, even during cleanup after a restart. Without a verified GX limit the controller withholds export requests.',
    FEED_IN_OFF_HELP,
  ],
  control_dc_coupled_feed_in: [
    'Controls the GX setting that allows DC-connected solar power to feed into the grid. It turns that switch on at normal prices and off during reduced feed-in.',
    'Example: with Price Threshold at 0 ct/kWh, a price of −1 turns the linked switch off. A price of 0 or more turns it on.',
    'This requires Feed-in Control, an active mode and GX support. Price unavailable leaves the last confirmed setting in place. Turning this option off stops further changes.',
  ],
  grid_feed_in_price_threshold: [
    'Sets the export price at which Feed-in Control changes between the normal and reduced export limits. Prices below this value use Reduced Max Feed-in. Prices equal to or above it use Default Max Feed-in.',
    'Example: with a threshold of 2 ct/kWh, a price of 1.9 uses the reduced limit. A price of exactly 2 uses the default limit.',
    'This only works while Feed-in Control is on. It also decides when the optional DC-coupled feed-in switch is turned on or off.',
  ],
  default_max_grid_feed_in: [
    'Sets the normal export limit, in watts, sent to Victron while Feed-in Control is on and the price is at or above Price Threshold.',
    'Example: 5000 W allows up to 5 kW of export through this limit. It does not tell the system to export 5 kW if that power is not available.',
    FEED_IN_OFF_HELP,
  ],
  reduced_max_grid_feed_in: [
    'Sets the export limit used when Feed-in Control is on and the price is below Price Threshold. A value of 0 W requests no export through this limit.',
    'Example: with this limit at 1000 W, a Discharge or PV Charge target of −3000 W is reduced to −1000 W during low-price periods, before any tighter grid limit.',
    'Min Grid Setpoint can restrict export further. This limit also applies to export requested by active Battery Power Control. It does not choose charging or discharging times.',
  ],
  blocked_charging_hours: [
    'Choose hours that Auto should skip when selecting grid charging times. A selected hour is blocked every day, using the Home Assistant time zone. Click it again to remove the block.',
    'Example: select 18 to stop Auto from choosing grid charging between 18:00 and 19:00 each day.',
    'A time you choose yourself in the Plan card or an active fixed plan can still use that hour. Force Charge and PV Charge can use blocked hours. Scheduled grid charging requires Charge Allowed, and battery level limits apply in all modes.',
  ],
  blocked_discharging_hours: [
    'Choose hours that Auto should skip when selecting discharge times. A selected hour is blocked every day, using the Home Assistant time zone. Click it again to remove the block.',
    'Example: select 07 and 08 to stop Auto from choosing discharge between 07:00 and 09:00 each day.',
    'A time you choose yourself in the Plan card or an active fixed plan can still use those hours. Force Discharge can use blocked hours. Scheduled discharge requires Discharge Allowed, and battery level limits apply in all modes.',
  ],
  replan_hours: [
    ...REPLAN_HOURS_HELP,
    'For example, select only 00 and 13 to refresh at 00:00 and 13:00 each day. Even with no hours selected, Recalculate and changes to Auto price thresholds can still rebuild the plan in Auto.',
  ],
  schedule_actions: [
    { heading: 'Recalculate', items: ['Builds a new Auto schedule from the available prices from now onward. Absolute mode uses fixed price limits; Relative mode uses price differences. Both use Charge and Discharge Durations. Auto mode and usable price data are required.', 'Example: tomorrow’s prices have arrived. Press Recalculate to include them in the plan.', 'It replaces your individual Charge and Discharge choices, keeps PV Charge periods, skips recurring blocked hours when choosing automatic times, and applies the active fixed plan again. It does not change the control mode.'] },
    { heading: 'Clear Schedule', items: ['Removes planned Charge, Discharge and PV Charge times. It also clears both lists of recurring blocked hours.', 'Example: use it to remove your current plan and daily blocks. Saved fixed plans are kept. If one is active, its times are immediately added back, so the plan may not be empty.', 'It does not change the mode, permission switches or Recalculation Hours. Force Charge or Force Discharge can keep running. A later Auto update can fill the plan again. Use Off if you want this controller to stop following charging and discharging plans; Victron can still control battery power.'] },
  ],
};

const RELATIVE_SETTINGS_HELP = {
  cheapest_hours_auto_charge: [
    'Charge Duration limits the total grid charging time Auto may select in Relative mode. It chooses the cheapest periods that meet Charge Price Delta, from now onward across available current and future prices.',
    'Example: with Charge Duration at 1 h, Auto can select four qualifying 15-minute periods, even if 3 hours qualify. It never splits a price period to fit; 0 h selects no automatic grid charging.',
    'The same saved duration applies in Absolute mode. If both rules select a period, charging wins. Charge Allowed, battery level limits, blocked hours, PV Charge times and fixed plans still apply.',
  ],
  expensive_hours_auto_discharge: [
    'Discharge Duration limits the total discharge time Auto may select in Relative mode. It chooses the most expensive periods that meet Discharge Price Delta, from now onward across available current and future prices.',
    'Example: with Discharge Duration at 2 h, Auto can select eight qualifying 15-minute periods, even if 4 hours qualify. It never splits a price period to fit; 0 h selects no automatic discharge.',
    'The same saved duration applies in Absolute mode. Charging wins overlapping selections without refilling discharge time. Discharge Allowed, battery level limits, blocked hours, PV Charge times and fixed plans still apply.',
  ],
  charge_price_threshold: [
    'In Relative mode, Charge Price Delta is a price difference, in ct/kWh. Subtract it from the highest available price to find the highest price Auto may choose for charging. Prices exactly at that result are included.',
    'Example: highest price 30, delta 10: 30 − 10 = 20 ct/kWh. Prices of 20 or less match. A delta of 0 allows prices up to 30. A negative delta of −5 allows prices up to 35.',
    'The highest price comes from all available current and future periods, including tomorrow or later, before blocked hours and PV Charge times are skipped. Auto takes the cheapest qualifying periods up to Charge Duration; 0 h selects none. Charging wins if both selections include the same period.',
    'Changing the delta in Auto rebuilds the schedule. Charge Allowed, battery level limits, blocked hours, PV Charge times and fixed plans still apply. Force Charge and times chosen manually do not use this price test.',
  ],
  discharge_price_threshold: [
    'In Relative mode, Discharge Price Delta is a price difference, in ct/kWh. Add it to the lowest available price to find the lowest price Auto may choose for discharge. Prices exactly at that result are included.',
    'Example: lowest price 5, delta 10: 5 + 10 = 15 ct/kWh. Prices of 15 or more match. A delta of 0 allows prices from 5 upward. A negative delta of −5 allows prices from 0 upward.',
    'The lowest price comes from all available current and future periods, including tomorrow or later, before blocked hours and PV Charge times are skipped. Auto takes the most expensive qualifying periods up to Discharge Duration; 0 h selects none. Charging wins if both selections include the same period, without refilling discharge time.',
    'Changing the delta in Auto rebuilds the schedule. Discharge Allowed, battery level limits, blocked hours, PV Charge times and fixed plans still apply. Force Discharge and times chosen manually do not use this price test.',
  ],
};

const HOURS = Array.from({ length: 24 }, (_, i) => i);

// How long an optimistic (pending) edit may linger without being
// confirmed by the real entity state (e.g. failed service call).
const PENDING_MAX_AGE_MS = 10000;

const COST_RANGES = {
  day:   { label: 'Day',   period: 'hour',  icon: 'mdi:calendar-today' },
  week:  { label: 'Week',  period: 'day',   icon: 'mdi:calendar-week' },
  month: { label: 'Month', period: 'day',   icon: 'mdi:calendar-month' },
  year:  { label: 'Year',  period: 'month', icon: 'mdi:calendar-range' },
};

// ────────────────────────────────────────────────────────────
// Main Card
// ────────────────────────────────────────────────────────────

class VictronChargeControllerCard extends LitElement {

  static get properties() {
    return {
      hass: { type: Object, noAccessor: true },
      config: { type: Object },
    };
  }

  constructor() {
    super();
    this._sliderEdit = null;
    // Threshold drag state
    this._thresholdDrag = null;
    this._thresholdHoldTimer = null;
    this._onThresholdPointerMoveBound = this._onThresholdPointerMove.bind(this);
    this._onThresholdPointerUpBound = this._onThresholdPointerUp.bind(this);
    this._onThresholdTouchMoveBound = this._onThresholdTouchMove.bind(this);
    // Blocked and replan hours are whole-list text entities with independent acknowledgements.
    this._hourEdits = {};
    // Pending threshold edits (until HA confirms them or the write fails)
    this._pendingThresholds = {};
    this._lastThresholdContext = null;
    this._costRange = 'day';
    this._costRangeOffsets = { day: 0, week: 0, month: 0, year: 0 };
    this._costMode = 'cost';
    this._costStatsState = { status: 'idle', key: null, points: [], error: null };
    this._tooltipBar = null;
    this._tooltipHideTimer = null;
    // Manual action picker state
    this._pickerBar = null;
    this._chartPeriods = {};
    this._pickerApplying = false;
    this._barHoldTimer = null;
    this._barHoldStart = null;
    this._barLongPressFired = false;
    this._onPickerKeyDownBound = this._onPickerKeyDown.bind(this);
    // Help dialog state
    this._helpOpen = false;
    this._helpTopic = null;
    this._helpTrigger = null;
    this._onHelpKeyDownBound = this._onHelpKeyDown.bind(this);
    // Plan view pages: 'auto' = auto-planned chart, number = fixed plan editor
    this._planPage = 'auto';
    this._fixedPlanNumber = null;
    // Optimistic pending state for service-based edits (mirror of the
    // _pendingThresholds pattern). Rendered immediately; cleared once the
    // real entity state catches up or the schedule is recalculated
    // (last_schedule_update change clears everything).
    this._pendingFixedPlanHours = {};   // plan -> { hour -> action }
    this._pendingActiveFixedPlan = undefined; // number | null | undefined (= none)
    this._pendingFixedPlanNames = {};   // plan -> { value, ts }
    this._pendingPlanActions = {};      // absolute start (legacy date:hour) -> action
    this._lastScheduleUpdateSeen = null;
    // Inline plan-rename editor state (detail view only)
    this._planNameEditing = false;
    this._planNameDraft = '';
    // Entity-id alias cache for suffixed registry variants + service-call
    // failure surfacing (the backend may be older than the card, or an
    // expected entity may be missing entirely).
    this._entityAliases = {};
    this._lastServiceError = null;
    this._priceFormulaDrafts = {};
    this._warnedMissingFixedPlans = false;
    this._planChartMode = 'price';
    this._folds = {};
    this._gxStatus = null;
    this._gxPoller = new WebSocketPoller(
      () => this._callWS({ type: 'victron_charge_control/gx_control_status' }),
      status => {
        this._gxStatus = typeof status?.connected === 'boolean' ? status : null;
        this.requestUpdate();
      }, 5000, { expirePending: true },
    );
    this._solarForecast = { usable: false, reason: 'Loading PV forecast' };
    this._forecastPoller = new ForecastPoller(message => this._callWS(message), state => {
      this._solarForecast = state;
      if (!state.usable) this._setPlanChartMode('price');
      this.requestUpdate();
    });
    this._onForecastVisibilityBound = () => {
      if (document.hidden) this._finishSlider();
      this._syncPolling();
      this._syncPlanTimers();
      if (!document.hidden) this.requestUpdate();
    };
  }

  get hass() { return this._hass; }

  set hass(value) {
    const previousSnapshot = this._integrationSnapshot;
    const previousContext = this._hassContext;
    if (this._hass?.connection !== value?.connection || value?.connected === false) {
      this._gxStatus = null;
      this._hourEdits = {};
      this._finishSlider();
    }
    this._hass = value;
    const snapshot = this._getIntegrationSnapshot();
    const context = [value?.connection, value?.connection?.connected, value?.connected,
      value?.config, value?.locale, value?.language];
    const changed = !previousSnapshot || previousSnapshot.prefix !== snapshot.prefix
      || previousSnapshot.entities.size !== snapshot.entities.size
      || [...snapshot.entities].some(([id, state]) => previousSnapshot.entities.get(id) !== state);
    if (changed) {
      this._entityAliases = {};
      if (this._thresholdDrag) {
        // Pointer-up can arrive before the queued render.
        const { context: dragContext, type, scale: { scaleMin, scaleMax, direction } } = this._thresholdDrag;
        const plot = this._priceChartData()?.plots.find(plot => plot.direction === direction);
        if (plot?.scale?.scaleMin !== scaleMin || plot?.scale?.scaleMax !== scaleMax
          || !this._thresholdContextMatches(dragContext, type)) this._finishThresholdDrag(false);
      }
    }
    if (this._sliderEdit && !this._sliderCurrent(this._sliderEdit)) this._finishSlider();
    this._hassContext = context;
    if (this.config?.view !== 'plan' || changed || !previousContext
      || context.some((item, index) => item !== previousContext[index])) {
      this.requestUpdate();
    }
  }

  _getIntegrationSnapshot() {
    const states = this.hass?.states;
    const prefix = this.config?.entity_prefix ?? DEFAULT_PREFIX;
    if (this._integrationSnapshot?.states === states && this._integrationSnapshot?.prefix === prefix) return this._integrationSnapshot;
    const match = new RegExp(`^[^.]+\\..*${VictronChargeControllerCard._escapeRegExp(prefix)}_`);
    const entities = new Map();
    for (const id of Object.keys(states || {})) if (match.test(id)) entities.set(id, states[id]);
    return this._integrationSnapshot = { states, prefix, entities };
  }

  connectedCallback() {
    super.connectedCallback();
    document.addEventListener('visibilitychange', this._onForecastVisibilityBound);
    this._syncPolling();
    this._syncPlanTimers();
    this.requestUpdate();
  }

  willUpdate() {
    // Native toggle events are deferred. Capture the current selection before
    // a failed poll removes the details elements and their stale contents.
    for (const section of this.renderRoot.querySelectorAll('details[data-fold]')) {
      this._folds[section.dataset.fold] = section.open;
    }
  }

  updated() {
    this._syncPolling();
    this._syncPlanTimers();
    if (this._sliderEdit?.input.isConnected === false) this._finishSlider();
    if (this.isConnected === false) this._chartPeriods = {};
    if (this._pickerBar && (this.config?.view !== 'plan' || this._planPage !== 'auto')) this._closePicker();
  }

  _syncPolling() {
    const visible = this.isConnected && !document.hidden && !!this.hass;
    const active = visible && this.config?.view === 'plan' && this._planPage === 'auto';
    this._forecastPoller.setActive(active, this.hass?.connection);
    const connection = this.hass?.connection;
    const canRead = visible && this.hass.connected !== false && !!(this.hass.callWS || connection?.sendMessagePromise);
    if (!canRead || connection !== this._gxPoller.connection) this._gxStatus = null;
    this._gxPoller.setActive(canRead, connection);
    const diagnostics = canRead && this.config?.view === 'diagnostics' && this._diagnosticsAdmin();
    if (!diagnostics || this._diagnostics?.poller.connection !== connection) {
      this._diagnostics?.stop();
      this._diagnostics = null;
    }
    if (diagnostics && !this._diagnostics) {
      this._diagnostics = new DiagnosticsView(
        message => this._callWS(message), (...args) => this.hass.callApi(...args), () => this.requestUpdate(), connection,
        (...args) => this.hass.fetchWithAuth(...args), this._folds,
      );
    }
  }

  _syncPlanTimers() {
    const active = this.isConnected && !document.hidden && !!this.hass;
    if (active && this.config?.view === 'plan') {
      if (this._planRefreshTimer == null) this._planRefreshTimer = setTimeout(() => {
        this._planRefreshTimer = null;
        this.requestUpdate();
      }, 60000 - Date.now() % 60000);
    } else {
      clearTimeout(this._planRefreshTimer);
      this._planRefreshTimer = null;
    }
    clearTimeout(this._pendingExpiryTimer);
    this._pendingExpiryTimer = null;
    if (!active) return;
    const pendings = [...Object.values(this._hourEdits).filter(edit => !edit.saving),
      ...Object.values(this._pendingFixedPlanNames),
      ...Object.values(this._pendingFixedPlanHours).flatMap(Object.values),
      ...Object.values(this._pendingPlanActions), this._pendingActiveFixedPlan].filter(Boolean);
    if (pendings.length) this._pendingExpiryTimer = setTimeout(() => {
      this._pendingExpiryTimer = null;
      this._clearStalePendings();
      this.requestUpdate();
    }, Math.max(0, Math.min(...pendings.map(pending => pending.ts + PENDING_MAX_AGE_MS)) - Date.now()));
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._finishSlider();
    this._hourEdits = {};
    this._forecastPoller.stop();
    this._gxPoller.stop();
    this.renderRoot?.querySelector?.('.message-dialog')?.close();
    this.renderRoot?.querySelector?.('.plan-legend-dialog')?.close();
    clearTimeout(this._serviceErrorTimer);
    this._serviceErrorTimer = null;
    this._diagnostics?.stop();
    this._diagnostics = null;
    this._gxStatus = null;
    clearTimeout(this._planRefreshTimer);
    this._planRefreshTimer = null;
    clearTimeout(this._pendingExpiryTimer);
    this._pendingExpiryTimer = null;
    this._chartPeriods = {};
    document.removeEventListener('visibilitychange', this._onForecastVisibilityBound);
    this._setPlanChartMode('price');
    this._finishThresholdDrag(false);
    if (this._tooltipHideTimer) clearTimeout(this._tooltipHideTimer);
    this._closePicker(false);
    if (this._barHoldTimer) {
      clearTimeout(this._barHoldTimer);
      this._barHoldTimer = null;
    }
    window.removeEventListener('keydown', this._onPickerKeyDownBound);
    this._closeHelp(false);
  }

  // ── Lovelace lifecycle ──────────────────────────────────

  setConfig(config) {
    this._finishSlider();
    this._hourEdits = {};
    if (this._pickerBar) this._closePicker();
    this._entityAliases = {};
    this._integrationSnapshot = null;
    this._priceFormulaDrafts = {};
    this._chartPeriods = {};
    this.config = {
      entity_prefix: DEFAULT_PREFIX,
      ...config,
      view: normalizeView(config.view),
    };
  }

  getCardSize() {
    return this.config?.view === 'overview' ? 6 : 12;
  }

  static getConfigElement() {
    return document.createElement(EDITOR_TAG);
  }

  static getStubConfig() {
    return { view: 'settings' };
  }

  // ── Entity helpers ──────────────────────────────────────

  static _escapeRegExp(text) {
    return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  /**
   * Resolve the entity id for a logical (domain, key) pair.
   *
   * The canonical id is `<domain>.<entity_prefix>_<key>`, but Home
   * Assistant can deviate from it in two situations:
   *   1. the entity registry hands out a numeric suffix
   *      (e.g. `..._fixed_plans_2`) when the preferred id was taken;
   *   2. the device was renamed (e.g. to "Garage Victron Charge Control"),
   *      so entities created after that get a device-name prefix
   *      (e.g. `sensor.garage_victron_charge_control_fixed_plans`).
   * The card therefore falls back to a suffix/substring match scoped to
   * the integration prefix so renamed or suffixed entities keep working.
   * Results are memoized per canonical id and re-validated against the
   * current hass states.
   */
  _eid(domain, key) {
    const states = this.hass?.states;
    const exact = `${domain}.${this.config.entity_prefix}_${key}`;
    if (!states || states[exact]) return exact;
    return this._resolveSuffixedEntity(states, domain, key, exact);
  }

  _resolveSuffixedEntity(states, domain, key, exact) {
    const alias = (this._entityAliases ||= {});
    const cached = alias[exact];
    if (cached !== undefined) {
      if (states[cached]) return cached;
      delete alias[exact];
    }
    const wanted = VictronChargeControllerCard._escapeRegExp(
      `${this.config.entity_prefix}_${key}`,
    );
    // Layer 1: canonical prefix at the start, optionally with a numeric
    // registry suffix. Layer 2: any device-name prefix in front of it
    // (e.g. `sensor.garage_victron_charge_control_fixed_plans`).
    const reStrict = new RegExp(`^${domain}\\.${wanted}(?:_\\d+)?$`);
    const reLoose = new RegExp(`^${domain}\\..*${wanted}(?:_\\d+)?$`);
    let best = null;
    for (const entityId of this._getIntegrationSnapshot().entities.keys()) {
      const layer = reStrict.test(entityId) ? 0 : (reLoose.test(entityId) ? 1 : null);
      if (layer === null) continue;
      // Prefer canonical ids over device-prefixed ones, then the shortest
      // id (fewest/lowest suffixes), then lexicographic order for a
      // deterministic pick.
      if (
        best === null
        || layer < best.layer
        || (layer === best.layer
          && (entityId.length < best.entityId.length
            || (entityId.length === best.entityId.length && entityId < best.entityId)))
      ) {
        best = { entityId, layer };
      }
    }
    if (best) {
      alias[exact] = best.entityId;
      return best.entityId;
    }
    return exact;
  }

  _state(domain, key) {
    return this.hass?.states?.[this._eid(domain, key)];
  }

  _val(domain, key) {
    return this._state(domain, key)?.state;
  }

  _priceFormulaState(key) {
    const value = this._val('text', key);
    return value == null || value === 'unknown' || value === 'unavailable' ? null : value;
  }

  async _savePriceFormula(key) {
    const draft = this._priceFormulaDrafts[key];
    if (!draft || draft.saving) return;
    draft.saving = true;
    let saved = false;
    const message = 'Could not save the price formula. Check the expression and try again.';
    if (this._priceFormulaState(key) !== null) {
      const value = draft.value.trim();
      saved = await this._callService('text', 'set_value', {
        entity_id: this._eid('text', key),
        value: DECIMAL_COMMA.test(value) ? value.replace(',', '.') : value,
      }, undefined, message);
    }
    // A later edit may have started while the service call was pending.
    if (this._priceFormulaDrafts[key] === draft) {
      if (saved) delete this._priceFormulaDrafts[key];
      else this._priceFormulaDrafts[key] = { value: draft.value, error: message };
      this.requestUpdate();
    }
  }

  _renderPriceFormulaField(key, label) {
    const value = this._priceFormulaState(key);
    const draft = this._priceFormulaDrafts[key];
    return html`
      <label class="price-formula-field">
        <span>${label} (ct/kWh)</span>
        <input type="text" autocapitalize="off" spellcheck="false"
          .value=${live(draft?.value ?? value ?? '')}
          aria-invalid=${!!draft?.error} aria-describedby=${draft?.error ? key : nothing}
          ?disabled=${value === null} placeholder=${value === null ? 'Unavailable' : 'Market price'}
          @input=${({ target }) => {
            this._priceFormulaDrafts[key] = { value: target.value };
            if (draft?.error) this.requestUpdate();
          }}
          @blur=${() => this._savePriceFormula(key)}
          @keydown=${e => {
            if (e.isComposing) return;
            if (e.key === 'Enter') e.target.blur();
            if (e.key === 'Escape') {
              e.preventDefault();
              delete this._priceFormulaDrafts[key];
              this.requestUpdate();
            }
          }}>
        ${draft?.error ? html`<small id=${key} role="alert">${draft.error}</small>` : nothing}
      </label>`;
  }

  _callService(domain, service, data, onFail, message = `${domain}.${service}`) {
    let result;
    try {
      // Suppress the raw HA error notification. The card shows a safe message below.
      result = this.hass.callService(domain, service, data, undefined, false);
    } catch (err) {
      result = Promise.reject(err);
    }
    return Promise.resolve(result).then(() => true).catch(() => {
      this._lastServiceError = { message, ts: Date.now() };
      if (onFail) onFail();
      this.requestUpdate();
      return false;
    });
  }

  _callWS(message) {
    if (this.hass?.callWS) return this.hass.callWS(message);
    if (this.hass?.connection?.sendMessagePromise) {
      return this.hass.connection.sendMessagePromise(message);
    }
    return Promise.reject(new Error('Home Assistant WebSocket API is unavailable'));
  }

  _setNumber(key, value, onFail) {
    this._callService('number', 'set_value', {
      entity_id: this._eid('number', key),
      value: Number(value),
    }, onFail);
  }

  _changeSwitch(key, input) {
    const requested = input.checked;
    const state = this._val('switch', key);
    // ha-switch changes its own property before dispatching change. Only HA confirms the new state.
    input.checked = state === 'on';
    if (input.disabled || typeof requested !== 'boolean' || !['on', 'off'].includes(state) || requested === input.checked) return;
    if (requested && ['battery_power_control', 'grid_consumer', 'measured_grid_import_limit'].includes(key)
      && this._powerSource(key).disabled) return;
    return this._callService('switch', requested ? 'turn_on' : 'turn_off', {
      entity_id: this._eid('switch', key),
    });
  }

  _gxReady() {
    const status = this._gxStatus;
    return !this._modePending && status?.connected === true && !status.migration_pending && !status.blocker
      && !status.cleanup?.length && !status.conflicts?.length;
  }

  _canSelectMode(mode) {
    return CONTROL_MODES.includes(this._val('select', 'control_mode')) && CONTROL_MODES.includes(mode)
      && (mode === 'off' || (this._gxReady() && this._gxStatus.latched === false && !gxFirstModeBlocked(this._gxStatus)));
  }

  _confirmPreviousForce(mode) {
    return !mode.startsWith('force_') || window.confirm(
      `Resume ${MODE_META[mode].label}? This can start immediately, even outside the plan.`,
    );
  }

  _selectMode(mode) {
    if (!this._canSelectMode(mode)) return;
    if (mode === this._gxStatus?.resume_mode && !this._confirmPreviousForce(mode)) return;
    return this._runModeAction('select', 'select_option', {
      entity_id: this._eid('select', 'control_mode'),
      option: mode,
    });
  }

  _canReleaseGxStop(stopId) {
    return this.hass.user?.is_admin && this._gxReady() && this._gxStatus.mode === 'off'
      && this._gxStatus.latched && !!stopId && this._gxStatus.stop_id === stopId;
  }

  _releaseGxStop(stopId) {
    if (!this._canReleaseGxStop(stopId)) return;
    return this._runModeAction('victron_charge_control', 'release_gx_stop', { stop_id: stopId });
  }

  _canResumeGxMode(mode) {
    return this.hass.user?.is_admin && this._gxReady() && this._gxStatus.mode === 'off'
      && this._gxStatus.latched === false && !gxFirstModeBlocked(this._gxStatus)
      && this._gxStatus.resume_mode === mode;
  }

  _resumeGxMode(mode) {
    if (!this._canResumeGxMode(mode) || !this._confirmPreviousForce(mode)) return;
    const data = { mode };
    if (mode.startsWith('force_')) data.confirm_force = true;
    return this._runModeAction('victron_charge_control', 'resume_gx_mode', data);
  }

  async _runModeAction(domain, service, data) {
    this._modePending = true;
    this._lastServiceError = null;
    this.requestUpdate();
    await this._callService(domain, service, data, undefined,
      'Check the latest GX status and your permissions before trying again.');
    // Disable activation until this refresh or a later poll supplies fresh status.
    this._gxStatus = null;
    this._modePending = false;
    this.requestUpdate();
    return this._gxPoller.refresh();
  }

  _pressButton(key) {
    this._callService('button', 'press', {
      entity_id: this._eid('button', key),
    });
  }

  _setPlanHourAction(hour, action, date) {
    const data = { hour, action };
    if (date) data.date = date;
    // Optimistically show the picked action until the schedule sensors
    // confirm it (or the plan is recalculated and the pending is cleared).
    if (date) {
      const slotKey = `${date}:${hour}`;
      this._pendingPlanActions[slotKey] = { action, ts: Date.now() };
      this.requestUpdate();
      return this._callService('victron_charge_control', 'set_hour_action', data, () => {
        delete this._pendingPlanActions[slotKey];
      });
    }
    return this._callService('victron_charge_control', 'set_hour_action', data);
  }

  // ── Fixed-plan helpers ──────────────────────────────────

  _clearStalePendings() {
    for (const [key, edit] of Object.entries(this._hourEdits)) {
      const current = this._hourState(key);
      if (current === null || edit.id !== this._eid('text', key)
        || (!edit.saving && (current === edit.value || !edit.earlier.has(current)
          || Date.now() - edit.ts >= PENDING_MAX_AGE_MS))) {
        delete this._hourEdits[key];
      }
    }
    // A coordinator push is atomic: when last_schedule_update changes, the
    // plan data in the same hass update already reflects it. Any schedule
    // recalculation (Recalculate button, replan hour, service edit) bumps
    // the timestamp, so a change here invalidates every optimistic value.
    const stamp = this._val('sensor', 'last_schedule_update');
    if (this._lastScheduleUpdateSeen === null) {
      this._lastScheduleUpdateSeen = stamp;
    } else if (stamp !== this._lastScheduleUpdateSeen) {
      this._lastScheduleUpdateSeen = stamp;
    this._pendingFixedPlanHours = {};
    this._pendingActiveFixedPlan = undefined;
    this._pendingFixedPlanNames = {};
    this._pendingPlanActions = {};
      return;
    }
    // Age-based fallback for pending values whose service call failed and
    // will never be confirmed by a matching entity state.
    const now = Date.now();
    for (const [plan, pending] of Object.entries(this._pendingFixedPlanNames)) {
      if (now - pending.ts >= PENDING_MAX_AGE_MS) delete this._pendingFixedPlanNames[plan];
    }
    for (const [plan, hourActions] of Object.entries(this._pendingFixedPlanHours)) {
      for (const [hour, pending] of Object.entries(hourActions)) {
        if (now - pending.ts >= PENDING_MAX_AGE_MS) delete hourActions[hour];
      }
      if (Object.keys(hourActions).length === 0) delete this._pendingFixedPlanHours[plan];
    }
    if (
      this._pendingActiveFixedPlan !== undefined
      && now - this._pendingActiveFixedPlan.ts >= PENDING_MAX_AGE_MS
    ) {
      this._pendingActiveFixedPlan = undefined;
    }
    for (const [key, pending] of Object.entries(this._pendingPlanActions)) {
      if (now - pending.ts >= PENDING_MAX_AGE_MS) delete this._pendingPlanActions[key];
    }
  }

  _getFixedPlans() {
    const entity = this._state('sensor', 'fixed_plans');
    const attrs = entity?.attributes || {};
    const plans = {};
    const raw = attrs.plans;
    if (raw && typeof raw === 'object') {
      for (const [num, planData] of Object.entries(raw)) {
        const plan = Number.parseInt(num, 10);
        if (Number.isNaN(plan)) continue;
        const data = planData && typeof planData === 'object' ? planData : {};
        plans[plan] = {
          charge_hours: this._parseHours((data.charge_hours || []).join(', ')),
          discharge_hours: this._parseHours((data.discharge_hours || []).join(', ')),
          pv_charge_hours: this._parseHours((data.pv_charge_hours || []).join(', ')),
          name: typeof data.name === 'string' ? data.name : '',
        };
      }
    }
    // Merge optimistic pending hour actions over the sensor state and
    // prune entries the sensor has already confirmed.
    for (const [plan, hourActions] of Object.entries(this._pendingFixedPlanHours)) {
      const planNum = Number.parseInt(plan, 10);
      if (Number.isNaN(planNum)) continue;
      const planData = plans[planNum] || {
        charge_hours: [], discharge_hours: [], pv_charge_hours: [],
      };
      const bucketFor = action => (
        action === 'charge' ? 'charge_hours'
          : (action === 'pv_charge' ? 'pv_charge_hours'
            : (action === 'discharge' ? 'discharge_hours' : null))
      );
      for (const [hourText, pending] of Object.entries(hourActions)) {
        const hour = Number.parseInt(hourText, 10);
        if (Number.isNaN(hour)) continue;
        const target = bucketFor(pending.action);
        let settled = true;
        for (const key of ['charge_hours', 'discharge_hours', 'pv_charge_hours']) {
          const has = planData[key].includes(hour);
          const expected = key === target;
          if (has !== expected) {
            settled = false;
            // Still pending: update the plan copy for rendering.
            planData[key] = expected
              ? [...planData[key], hour].sort((a, b) => a - b)
              : planData[key].filter(h => h !== hour);
          }
        }
        // Real state caught up: drop the pending entry.
        if (settled) delete hourActions[hour];
      }
      if (Object.keys(hourActions).length === 0) delete this._pendingFixedPlanHours[plan];
      plans[planNum] = planData;
    }
    // Pending activation state overrides the sensor until it matches.
    let active = attrs.active == null ? null : Number.parseInt(attrs.active, 10);
    active = Number.isNaN(active) ? null : active;
    if (this._pendingActiveFixedPlan !== undefined) {
      if (this._pendingActiveFixedPlan.value === active) {
        this._pendingActiveFixedPlan = undefined;
      } else {
        active = this._pendingActiveFixedPlan.value;
      }
    }
    // Pending display names override the sensor until they match.
    for (const [plan, pending] of Object.entries(this._pendingFixedPlanNames)) {
      const planNum = Number.parseInt(plan, 10);
      if (Number.isNaN(planNum)) continue;
      const planData = plans[planNum] || {
        charge_hours: [], discharge_hours: [], pv_charge_hours: [], name: '',
      };
      if (planData.name === pending.value) {
        delete this._pendingFixedPlanNames[plan];
      } else {
        planData.name = pending.value;
        plans[planNum] = planData;
      }
    }
    return { plans, active };
  }

  _nextFixedPlanNumber(plans) {
    for (let n = 1; n <= 8; n += 1) {
      if (!plans[n]) return n;
    }
    return null;
  }

  _setFixedPlanHour(plan, hour, action, onFail) {
    this._callService('victron_charge_control', 'set_fixed_plan_hour', {
      plan, hour, action,
    }, onFail);
  }

  _toggleFixedPlanHour(plan, hour, action, hours) {
    // Compute the resulting action from the *merged* (pending + sensor)
    // state so rapid clicks toggle the visible selection correctly.
    const { plans } = this._getFixedPlans();
    const planData = plans[plan] || { charge_hours: [], discharge_hours: [], pv_charge_hours: [] };
    const inClickedRow = hours.includes(hour);
    const current = inClickedRow ? action
      : (planData.charge_hours.includes(hour) ? 'charge'
        : (planData.pv_charge_hours.includes(hour) ? 'pv_charge'
          : (planData.discharge_hours.includes(hour) ? 'discharge' : 'idle')));
    const next = inClickedRow ? 'idle' : action;
    if (current === next) return;
    const hourActions = this._pendingFixedPlanHours[plan] || {};
    const pending = { action: next, ts: Date.now() };
    hourActions[hour] = pending;
    this._pendingFixedPlanHours[plan] = hourActions;
    this._setFixedPlanHour(plan, hour, next, () => {
      // Service call failed: drop the doomed optimistic state right away
      // instead of waiting for the pending age-out.
      if (this._pendingFixedPlanHours[plan]?.[hour] === pending) {
        delete this._pendingFixedPlanHours[plan][hour];
        if (Object.keys(this._pendingFixedPlanHours[plan]).length === 0) {
          delete this._pendingFixedPlanHours[plan];
        }
      }
    });
    this.requestUpdate();
  }

  _activateFixedPlan(plan, isActive) {
    // Optimistically switch the visible activation state until the
    // select entity catches up.
    const pending = { value: isActive ? null : plan, ts: Date.now() };
    this._pendingActiveFixedPlan = pending;
    this._callService('select', 'select_option', {
      entity_id: this._eid('select', 'active_fixed_plan'),
      option: isActive ? 'off' : String(plan),
    }, () => {
      if (this._pendingActiveFixedPlan === pending) {
        this._pendingActiveFixedPlan = undefined;
      }
    });
    this.requestUpdate();
  }

  _fixedPlanDisplayName(planNumber, planData) {
    const name = planData?.name || '';
    return name || `Fixed Plan ${planNumber}`;
  }

  _beginFixedPlanRename(planNumber) {
    const { plans } = this._getFixedPlans();
    this._planNameEditing = true;
    this._planNameDraft = plans[planNumber]?.name || '';
    this.requestUpdate();
    setTimeout(() => {
      this.renderRoot?.querySelector('.plan-name-input')?.focus();
    }, 0);
  }

  _cancelFixedPlanRename() {
    this._planNameEditing = false;
    this._planNameDraft = '';
    this.requestUpdate();
  }

  _confirmFixedPlanRename(planNumber) {
    const name = (this._planNameDraft || '').trim().slice(0, 10);
    this._planNameEditing = false;
    this._planNameDraft = '';
    const { plans } = this._getFixedPlans();
    const current = plans[planNumber]?.name || '';
    if (name !== current) {
      // Optimistically show the new name until the sensor catches up.
      const pending = { value: name, ts: Date.now() };
      this._pendingFixedPlanNames[planNumber] = pending;
      this._callService('victron_charge_control', 'set_fixed_plan_name', {
        plan: planNumber, name,
      }, () => {
        if (this._pendingFixedPlanNames[planNumber] === pending) {
          delete this._pendingFixedPlanNames[planNumber];
        }
      });
    }
    this.requestUpdate();
  }

  _removeFixedPlan(plan) {
    this._callService('victron_charge_control', 'remove_fixed_plan', { plan });
    this._planNameEditing = false;
    this._planNameDraft = '';
    if (this._fixedPlanNumber === plan) {
      this._fixedPlanNumber = null;
      this._planPage = 'auto';
    }
  }

  // ── Blocked-hours helpers ───────────────────────────────

  _parseHours(value) {
    if (!value || value === 'unknown' || value === 'unavailable') return [];
    return value
      .split(',')
      .map(s => parseInt(s.trim(), 10))
      .filter(n => !isNaN(n) && n >= 0 && n <= 23);
  }

  _normalizePlanAction(action) {
    if (action === 'charge' || action === 'pv_charge' || action === 'discharge' || action === 'blocked') return action;
    return 'idle';
  }

  _enrichPlanDisplayState(plan) {
    const attributes = this._state('sensor', 'charge_plan')?.attributes || {};
    const slotKey = entry => Number.isFinite(Date.parse(entry.start_time)) ? String(Date.parse(entry.start_time)) : `${entry.date}:${entry.hour}`;
    const blockedChargingHours = attributes.blocked_charging_hours ?? this._parseHours(this._val('text', 'blocked_charging_hours'));
    const blockedDischargingHours = attributes.blocked_discharging_hours ?? this._parseHours(this._val('text', 'blocked_discharging_hours'));

    return normalizePlan(plan).map(entry => {
      const hour = entry.hour;
      const key = slotKey(entry);
      const blockedCharging = blockedChargingHours.includes(hour) || entry.action === 'blocked_charging' || entry.action === 'blocked';
      const blockedDischarging = blockedDischargingHours.includes(hour) || entry.action === 'blocked_discharging' || entry.action === 'blocked';

      let displayAction = this._normalizePlanAction(entry.action);
      // Published actions are authoritative; structured schedules support older plans without actions.
      if (entry.action == null) {
        for (const [action, name] of [['discharge', 'discharge_hours'], ['charge', 'charge_hours'], ['pv_charge', 'pv_charge_hours']]) {
          if (attributes[name]?.some(slot => slotKey(slot) === key)) displayAction = action;
        }
      }

      // Optimistic pending edit wins over the last known schedule state;
      // cleared as soon as the schedule sensors reflect the picked action.
      const pending = this._pendingPlanActions[key];
      if (pending) {
        if (pending.action === displayAction) {
          delete this._pendingPlanActions[key];
        } else {
          displayAction = pending.action;
        }
      }

      return {
        ...entry,
        displayAction,
        blockedCharging,
        blockedDischarging,
      };
    });
  }

  _hourState(key) {
    const value = this._val('text', key);
    return value == null || value === 'unavailable' || value === 'unknown' ? null : value;
  }

  _selectedHours(edit) {
    const hours = new Set(this._parseHours(edit.value));
    for (const [hour, selected] of edit.queued) {
      if (selected) hours.add(hour);
      else hours.delete(hour);
    }
    return [...hours].sort((a, b) => a - b);
  }

  async _toggleHour(key, hour) {
    const current = this._hourState(key);
    if (current === null) return;
    // text.set_value replaces the entire list. Serialize writes per entity and
    // retain clicks made while waiting as explicit selections, including removals.
    const edit = this._hourEdits[key] ??= {
      id: this._eid('text', key), value: current, queued: new Map(), earlier: new Set(),
    };
    edit.queued.set(hour, !this._selectedHours(edit).includes(hour));
    this.requestUpdate();
    if (edit.saving) return;
    edit.saving = true;
    while (edit.queued.size) {
      if (edit.id !== this._eid('text', key) || this._hourState(key) === null) {
        delete this._hourEdits[key];
        break;
      }
      const previous = edit.value;
      edit.value = this._selectedHours(edit).join(', ');
      edit.queued.clear();
      if (edit.value === previous) break;
      const saved = await this._callService('text', 'set_value', { entity_id: edit.id, value: edit.value });
      if (this._hourEdits[key] !== edit) return;
      // Base queued clicks on fresh HA changes, ignoring late echoes of older lists.
      if (saved) edit.earlier.add(previous);
      else edit.value = previous;
      const latest = this._hourState(key);
      if (latest !== null && latest !== edit.value && !edit.earlier.has(latest)) {
        edit.earlier.add(edit.value);
        edit.value = latest;
      }
    }
    edit.saving = false;
    edit.ts = Date.now();
    this.requestUpdate();
  }

  _planTimeZone() {
    return this._state('sensor', 'charge_plan')?.attributes?.time_zone || this.hass?.config?.time_zone || this._solarForecast.time_zone;
  }

  _periodLabel(entry, timeZone = this._planTimeZone()) {
    return Number.isFinite(entry.start) ? `${forecastTime(entry.start, timeZone)}–${forecastTime(entry.end, timeZone)}`
      : `${String(entry.hour).padStart(2, '0')}:${String(entry.minute || 0).padStart(2, '0')}`;
  }

  _planHourGroups(periods) {
    const groups = new Map();
    periods.forEach((entry, index) => {
      const start = entry.start - (entry.minute || 0) * 60000;
      const key = Number.isFinite(start) ? start : `${entry.date}:${entry.hour}`;
      if (!groups.has(key)) groups.set(key, { hour: entry.hour, start, end: start + 3600000, index, entries: [] });
      groups.get(key).entries.push(entry);
    });
    return [...groups.values()];
  }

  _periodIdentity(entry) {
    return entry.start_time ? `${Date.parse(entry.start_time)}:${entry.end}` : `${entry.date}:${entry.hour}`;
  }

  _editablePeriod(entry, group) {
    return entry.price != null && Number.isFinite(Number(entry.price))
      && (!Number.isFinite(entry.end) || entry.end > Date.now())
      && (!entry.start_time || (Number.isFinite(entry.start) && entry.end > entry.start && entry.start >= group.start && entry.end <= group.end
        && Date.parse(entry.start_time) === entry.start && Date.parse(entry.end_time) === entry.end));
  }

  _planBarGeometry(entry, colX, colW) {
    const left = entry.minute ? 0.25 : 1;
    const endMinute = (entry.minute || 0) + (entry.end - entry.start) / 60000;
    const right = Number.isFinite(endMinute) && endMinute % 60 ? 0.25 : 1;
    return { x: colX + left, w: Math.max(0, colW - left - right) };
  }

  _setPlanSlotAction(entry, action) {
    if (entry.price == null || !Number.isFinite(Number(entry.price)) || (Number.isFinite(entry.end) && entry.end <= Date.now())) return;
    if (!entry.start_time) return this._setPlanHourAction(entry.hour, action, entry.date);
    const key = String(Date.parse(entry.start_time));
    if (!Number.isFinite(entry.start) || !(entry.end > entry.start)) return;
    const pending = { action, ts: Date.now() };
    this._pendingPlanActions[key] = pending;
    this.requestUpdate();
    return this._callService('victron_charge_control', 'set_slot_action', { start_time: entry.start_time, action }, () => {
      if (this._pendingPlanActions[key] === pending) delete this._pendingPlanActions[key];
    });
  }

  // ── Reusable render fragments ───────────────────────────

  _renderSection(title, icon, content, helpKey = null) {
    return html`
      <div class="section">
        <div class="section-header">
          <ha-icon .icon=${icon}></ha-icon>
          <span>${title}</span>
          ${helpKey ? this._renderHelpIcon(title, helpKey) : nothing}
        </div>
        <div class="section-content">${content}</div>
      </div>`;
  }

  _renderHelpLabel(label, key, className = 'control-label', unit = null, source = '') {
    return html`<button type="button" class="${className} setting-help-label"
      aria-label=${`Help for ${label}`} aria-description=${source || nothing} title=${source || nothing} aria-haspopup="dialog"
      @click=${(e) => this._openHelp({ key, label, unit, source }, e.currentTarget)}
    >${label}</button>`;
  }

  _renderHelpIcon(label, key) {
    const summary = SETTINGS_HELP[key]?.[0];
    return html`<button type="button" class="setting-help-icon"
      aria-label=${`Help for ${label}`} title=${typeof summary === 'string' ? summary : `Help for ${label}`} aria-haspopup="dialog"
      @click=${(e) => this._openHelp({ key, label }, e.currentTarget)}
    ><ha-icon icon="mdi:help-circle-outline"></ha-icon></button>`;
  }

  _sliderLimits(numberKey) {
    const { min = 0, max = 100, step = 1 } = this._state('number', numberKey)?.attributes ?? {};
    return { min, max, step };
  }

  _powerSource(key) {
    const state = this._state('switch', key);
    const attrs = state?.attributes ?? {};
    const prefix = key === 'measured_grid_import_limit' ? 'grid_' : '';
    const entity = attrs[`${prefix}source_entity`];
    const source = typeof entity === 'string' && /^sensor\.[a-z0-9_]+$/.test(entity) ? entity : '';
    const configured = attrs[`${prefix}source_configured`] ?? Boolean(source);
    // Older switches may expose only the source entity or watts without an availability flag.
    const watts = attrs[`${prefix}power_w`];
    let available = attrs[`${prefix}source_available`];
    if (available == null) {
      const reading = this.hass?.states?.[source]?.state;
      available = watts === undefined
        ? typeof reading === 'string' && reading.trim() !== '' && Number.isFinite(Number(reading))
        : Number.isFinite(watts);
    }
    const disabled = state?.state !== 'on' && (state?.state !== 'off' || !configured || available !== true);
    return { configured, disabled, source };
  }

  _renderToggle(label, switchKey, disabled = false, disabledReason = '', source = '') {
    const on = this._val('switch', switchKey) === 'on';
    return html`
      <div class="control-row toggle-row">
        ${this._renderHelpLabel(label, switchKey, 'control-label', null, source)}
        <span class="toggle-tooltip" title=${disabledReason || nothing}
          tabindex=${disabledReason ? '0' : nothing}
          role=${disabledReason ? 'group' : nothing}
          aria-label=${disabledReason ? `${label}: ${disabledReason}` : nothing}>
          <ha-switch
            aria-label=${label}
            .checked=${live(on)}
            .disabled=${disabled}
            @change=${e => this._changeSwitch(switchKey, e.currentTarget)}
          ></ha-switch>
        </span>
      </div>`;
  }

  _renderGridConsumer() {
    const { configured, disabled, source } = this._powerSource('grid_consumer');
    const message = configured ? 'Grid Consumer switch is unavailable. Check the power reading.'
      : 'Configure a Grid consumer power sensor in the integration options to enable Grid Consumer.';
    return this._renderToggle('Grid Consumer', 'grid_consumer', disabled, disabled ? message : '', source);
  }

  _renderBatteryPowerControl(showDisableDischarge = true) {
    const state = this._state('switch', 'battery_power_control');
    const paired = state?.attributes?.feedback_source === 'grid_and_battery';
    const limitStatus = this._state('switch', 'measured_grid_import_limit')?.attributes?.limit_status;
    const gridFallback = {
      active: 'The grid meter continues to limit charging.',
      limited: 'The grid meter continues to limit charging.',
      battery_contribution_unknown: 'The grid meter continues to limit charging.',
      import_limit_reached: 'Grid charging is paused at the import limit.',
      grid_meter_unavailable: 'Grid charging is paused until the grid meter reports again.',
      disabled: 'The controller uses the normal grid target.',
      inactive: 'The controller uses the normal grid target.',
    }[limitStatus];
    const { configured, disabled, source } = this._powerSource('battery_power_control');
    const message = !configured
      ? 'GX battery power is unavailable. Check the GX connection and battery readings.'
      : disabled
        ? 'Battery Power Control switch or battery reading is unavailable.'
        : state.state === 'on' ? ({
          inactive: 'Battery feedback is inactive for the current action; grid-only control is active.',
          waiting: paired ? 'Waiting for settled grid and battery reports before the next feedback adjustment.'
            : 'Waiting for a baseline or settled battery reading before the next feedback adjustment.',
          active: paired ? 'Measured grid and battery power are controlling the grid target.'
            : 'Battery feedback is active; Charge / Discharge Power targets battery watts.',
          fallback: paired ? ['Grid and battery reports cannot be paired.', gridFallback,
            'Battery feedback resumes when fresh, matching readings arrive.'].filter(Boolean).join(' ')
            : 'Battery power is invalid, unavailable or stale; grid-only control is active with the existing offsets. Feedback resumes when ready.',
        }[state.attributes.feedback_status] || '') : '';
    return this._renderTogglePair([
      { label: 'Battery Power Control', key: 'battery_power_control', disabled, tooltip: message, source },
      ...(showDisableDischarge ? [{
        label: 'Disable Discharge', key: 'disable_discharge',
        tooltip: ['on', 'off'].includes(this._val('switch', 'disable_discharge')) ? ''
          : 'Disable Discharge requires the GX maximum discharge power override.',
      }] : []),
    ]);
  }

  _renderTogglePair(items) {
    return html`
      <div class="control-row toggle-pair">
        ${items.map(({ label, key, disabled: unavailable = false, tooltip = '', source }) => {
          const state = this._val('switch', key);
          const on = state === 'on';
          const disabled = unavailable || (state !== 'on' && state !== 'off');
          return html`
            <div class="toggle-pair-item" title=${tooltip || nothing}
              tabindex=${disabled && tooltip ? '0' : nothing}>
              ${this._renderHelpLabel(label, key, 'control-label', null, source)}
              <ha-switch
                aria-label=${label}
                .checked=${live(on)}
                .disabled=${disabled}
                @change=${e => this._changeSwitch(key, e.currentTarget)}
              ></ha-switch>
            </div>
          `;
        })}
      </div>`;
  }

  _renderPlanControls() {
    const charge = this._state('switch', 'charge_allowed');
    const discharge = this._state('switch', 'discharge_allowed');
    if (!charge || !discharge) return nothing;

    const chargeOn = charge.state === 'on';
    const dischargeOn = discharge.state === 'on';

    return html`
      <div class="plan-controls">
        <div class="plan-control-toggle">
          <ha-icon icon="mdi:battery-plus"></ha-icon>
          <span class="plan-control-label">Charge allowed</span>
          <ha-switch aria-label="Charge Allowed"
            .checked=${live(chargeOn)}
            .disabled=${!['on', 'off'].includes(charge.state)}
            @change=${e => this._changeSwitch('charge_allowed', e.currentTarget)}
          ></ha-switch>
        </div>
        <div class="plan-control-toggle">
          <ha-icon icon="mdi:battery-minus"></ha-icon>
          <span class="plan-control-label">Discharge allowed</span>
          <ha-switch aria-label="Discharge Allowed"
            .checked=${live(dischargeOn)}
            .disabled=${!['on', 'off'].includes(discharge.state)}
            @change=${e => this._changeSwitch('discharge_allowed', e.currentTarget)}
          ></ha-switch>
        </div>
      </div>
    `;
  }

  _renderSlider(label, key, unit = '') {
    const obj = this._state('number', key);
    if (!obj) return nothing;
    const available = isNumericState(obj.state);
    const { min, max, step } = this._sliderLimits(key);
    const edit = this._sliderEdit?.key === key ? this._sliderEdit : null;
    const value = edit?.value ?? (available ? String(Number(obj.state)) : String(min));
    const position = max > min ? (Number(value) - min) / (max - min) : 0;
    return html`
      <div class="control-row slider-row">
        ${this._renderHelpLabel(label, key, 'control-label', unit)}
        <div class="slider-wrap">
          <div class="slider-container">
            <input type="range"
              aria-label=${label} aria-description="Hold to drag. Use arrows to preview, Enter to save, Escape to cancel."
              class=${edit?.unlocked ? 'unlocked' : ''}
              min=${min} max=${max} step=${step}
              .value=${live(value)}
              .disabled=${!available}
              @input=${e => this._previewSlider(e.target, key)}
              @keydown=${e => this._sliderKey(e, key)}
              @blur=${e => this._finishSlider(e.target)}
              @pointerdown=${e => this._startSlider(e.target, key, e.pointerId)}
              @pointerup=${e => this._finishSlider(e.target, true, e.pointerId)}
              @pointercancel=${e => this._finishSlider(e.target, false, e.pointerId)}
              @lostpointercapture=${e => this._finishSlider(e.target, false, e.pointerId)}
            />
            ${edit?.unlocked ? html`<span class="slider-tooltip" style=${`left:calc(${position * 100}% + ${(0.5 - position) * 16}px)`}>${value}${unit}</span>` : nothing}
            <div class="slider-hold-progress ${edit ? edit.unlocked ? 'done' : 'active' : ''}"></div>
          </div>
          <span class="slider-value">${available ? value + unit : '–'}</span>
        </div>
        ${edit?.keyboard ? html`<small>Enter to save · Escape to cancel</small>` : nothing}
      </div>`;
  }

  _sliderCurrent(edit) {
    const { min, max, step } = this._sliderLimits(edit.key);
    return !edit.input.disabled && this._eid('number', edit.key) === edit.id
      && this._val('number', edit.key) === edit.initial
      && min === edit.min && max === edit.max && step === edit.step
      && (!edit.key.endsWith('_price_threshold') || edit.relative === this._relativeAutoMode());
  }

  _startSlider(input, key, pointerId) {
    this._finishSlider();
    const initial = this._val('number', key);
    if (input.disabled || !isNumericState(initial)) return;
    const keyboard = pointerId == null;
    const edit = this._sliderEdit = {
      key, id: this._eid('number', key), input, pointerId, keyboard, unlocked: keyboard,
      // A native range can round HA's value to its step even before the first input event.
      initial, value: String(Number(initial)), ...this._sliderLimits(key), relative: this._relativeAutoMode(),
    };
    if (!keyboard) {
      edit.timer = setTimeout(() => {
        if (this._sliderEdit !== edit) return;
        edit.unlocked = true;
        this.requestUpdate();
      }, 1000);
    }
    this.requestUpdate();
  }

  _sliderKey(e, key) {
    if (e.key === 'Escape' || e.key === 'Enter') {
      e.preventDefault();
      this._finishSlider(e.target, e.key === 'Enter' && this._sliderEdit?.keyboard);
    } else if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'].includes(e.key)) {
      if (!this._sliderEdit) this._startSlider(e.target, key);
      if (!this._sliderEdit?.keyboard) e.preventDefault();
    }
  }

  _previewSlider(input, key) {
    const edit = this._sliderEdit;
    if (edit?.input !== input || !edit.unlocked || !this._sliderCurrent(edit)) {
      input.value = this._val('number', key);
      return;
    }
    edit.value = input.value;
    this.requestUpdate();
  }

  _finishSlider(input, commit = false, pointerId) {
    const edit = this._sliderEdit;
    if (!edit || (input && input !== edit.input) || (pointerId != null && pointerId !== edit.pointerId)) return;
    clearTimeout(edit.timer);
    this._sliderEdit = null;
    const value = Number(edit.value);
    edit.input.value = this._val('number', edit.key);
    if (commit && edit.unlocked && this._sliderCurrent(edit) && value !== Number(edit.initial)
      && Number.isFinite(value) && value >= edit.min && value <= edit.max) {
      this._setNumber(edit.key, value);
    }
    this.requestUpdate();
  }

  // ── Threshold drag handlers ─────────────────────────────

  _relativeAutoMode() {
    return this._val('switch', 'relative_auto_mode') === 'on';
  }

  _priceThresholdLabel(type) {
    return `${type === 'charge' ? 'Charge' : 'Discharge'} Price ${this._relativeAutoMode() ? 'Delta' : 'Threshold'}`;
  }

  _priceThresholdContext() {
    const plan = this._state('sensor', 'charge_plan');
    const attrs = ['unknown', 'unavailable'].includes(plan?.state) ? null : plan?.attributes;
    return {
      relative: this._relativeAutoMode(),
      min: Number.isFinite(attrs?.price_reference_min) ? attrs.price_reference_min : null,
      max: Number.isFinite(attrs?.price_reference_max) ? attrs.price_reference_max : null,
    };
  }

  _thresholdContextMatches(context, type) {
    const current = this._priceThresholdContext();
    return context && context.relative === current.relative && context.min === current.min && context.max === current.max
      && context.value === this._val('number', `${type}_price_threshold`);
  }

  _syncThresholdContext() {
    const context = this._priceThresholdContext();
    if (this._lastThresholdContext && context.relative !== this._lastThresholdContext.relative) this._pendingThresholds = {};
    if (this._thresholdDrag && !this._thresholdContextMatches(this._thresholdDrag.context, this._thresholdDrag.type)) this._finishThresholdDrag(false);
    this._lastThresholdContext = context;
    return context;
  }

  _thresholdCutoff(type, value, context) {
    if (!Number.isFinite(value)) return null;
    if (!context.relative) return value;
    const reference = type === 'charge' ? context.max : context.min;
    if (reference === null) return null;
    return type === 'charge' ? reference - value : reference + value;
  }

  _thresholdChartPrice(type, price, context, scale) {
    if (!scale || !Number.isFinite(price)) return null;
    const { scaleMin, scaleMax } = scale;
    const reference = context?.relative ? (type === 'charge' ? context.max : context.min) : 0;
    // The reference and delta can be much larger than their resulting cutoff.
    const tolerance = bound => 2 * Number.EPSILON * Math.max(Math.abs(reference), Math.abs(price), Math.abs(bound));
    const fromMin = price - scaleMin;
    const fromMax = scaleMax - price;
    const minTolerance = tolerance(scaleMin);
    const maxTolerance = tolerance(scaleMax);
    if (fromMin < -minTolerance || fromMax < -maxTolerance) return null;
    if (fromMin <= minTolerance) return scaleMin;
    if (fromMax <= maxTolerance) return scaleMax;
    return price;
  }

  _priceCutoffs(context = this._priceThresholdContext(), acknowledge = false) {
    const cutoffs = {};
    const pending = !this._lastThresholdContext || this._lastThresholdContext.relative === context.relative
      ? this._pendingThresholds : {};
    for (const type of ['charge', 'discharge']) {
      const value = parseFloat(this._val('number', `${type}_price_threshold`));
      const override = pending[type]?.value;
      const matched = override !== undefined && Math.abs(value - override) < 0.001;
      if (acknowledge && matched) delete pending[type];
      cutoffs[`${type}Threshold`] = this._thresholdCutoff(type, matched ? value : override ?? value, context);
    }
    return cutoffs;
  }

  _svgYToPrice(svgY, scale) {
    const { scaleMin, scaleRange, padT, plotH } = scale;
    const clamped = Math.max(padT, Math.min(padT + plotH, svgY));
    return scaleMin + ((padT + plotH - clamped) / plotH) * scaleRange;
  }

  _clientToSvgY(clientY, svgEl) {
    const pt = svgEl.createSVGPoint();
    pt.x = 0;
    pt.y = clientY;
    const svgPt = pt.matrixTransform(svgEl.getScreenCTM().inverse());
    return svgPt.y;
  }

  _addThresholdDragListeners() {
    const opts = { passive: false, capture: true };
    document.addEventListener('pointermove', this._onThresholdPointerMoveBound, opts);
    document.addEventListener('pointerup', this._onThresholdPointerUpBound, opts);
    document.addEventListener('pointercancel', this._onThresholdPointerUpBound, opts);
    window.addEventListener('touchmove', this._onThresholdTouchMoveBound, opts);
  }

  _removeThresholdDragListeners() {
    document.removeEventListener('pointermove', this._onThresholdPointerMoveBound, true);
    document.removeEventListener('pointerup', this._onThresholdPointerUpBound, true);
    document.removeEventListener('pointercancel', this._onThresholdPointerUpBound, true);
    window.removeEventListener('touchmove', this._onThresholdTouchMoveBound, true);
  }

  _finishThresholdDrag(commit = true) {
    this._removeThresholdDragListeners();

    if (this._thresholdHoldTimer) {
      clearTimeout(this._thresholdHoldTimer);
      this._thresholdHoldTimer = null;
    }

    if (!this._thresholdDrag) return;
    const { type, scale, unlocked, value, group, pointerId, context, restore } = this._thresholdDrag;
    this._thresholdDrag = null;
    group.classList.remove('threshold-holding', 'threshold-unlocked');
    this.classList.remove('threshold-drag-active');

    if (pointerId !== undefined && group.hasPointerCapture) {
      try {
        if (group.hasPointerCapture(pointerId)) group.releasePointerCapture(pointerId);
      } catch (_err) {
        // Some mobile WebViews throw if the pointer has already been canceled.
      }
    }

    // Restore the preview so Lit can render the confirmed or pending cutoff.
    restore?.();
    if (commit && unlocked && value != null && this._thresholdContextMatches(context, type)) {
      const rounded = context.relative || scale.direction ? value : Math.round(value * 100) / 100;
      const previous = this._pendingThresholds[type]?.value ?? parseFloat(context.value);
      const unchanged = scale.direction && Math.abs(rounded - previous) < 1e-10;
      if (!unchanged) {
        const pending = { value: rounded };
        this._pendingThresholds[type] = pending;
        this._setNumber(`${type}_price_threshold`, rounded, () => {
          if (this._pendingThresholds[type] !== pending) return;
          delete this._pendingThresholds[type];
          if (this._thresholdDrag?.type === type) this._finishThresholdDrag(false);
        });
        this.requestUpdate();
      }
    }
  }

  _onThresholdPointerDown(e, type, scale) {
    e.preventDefault();
    e.stopPropagation();
    if (this._thresholdDrag) this._finishThresholdDrag(false);
    const context = { ...this._syncThresholdContext(), value: this._val('number', `${type}_price_threshold`) };
    if (context.relative && (type === 'charge' ? context.max : context.min) === null) return;

    const group = e.currentTarget;
    const svgEl = group.closest('svg');
    const pointerId = e.pointerId;
    const lines = Array.from(group.querySelectorAll('line'), line => [line, line.getAttribute('y1'), line.getAttribute('y2')]);
    const label = group.querySelector('text');
    const labelY = label?.getAttribute('y');
    const text = label?.lastChild?.nodeType === 3 ? label.lastChild : null;
    const labelText = text?.nodeValue;
    // Lit caches bindings, so rerendering alone cannot undo direct SVG edits.
    const restore = () => {
      lines.forEach(([line, y1, y2]) => { line.setAttribute('y1', y1); line.setAttribute('y2', y2); });
      if (label) label.setAttribute('y', labelY);
      if (text) text.nodeValue = labelText;
    };

    // Start hold timer
    if (this._thresholdHoldTimer) clearTimeout(this._thresholdHoldTimer);
    this._thresholdDrag = { type, scale, group, svgEl, pointerId, context, restore, unlocked: false, price: null, value: null };
    group.classList.add('threshold-holding');
    this.classList.add('threshold-drag-active');
    this._addThresholdDragListeners();

    if (group.setPointerCapture && pointerId !== undefined) {
      try {
        group.setPointerCapture(pointerId);
      } catch (_err) {
        // Pointer capture is best effort in embedded mobile WebViews.
      }
    }

    this._thresholdHoldTimer = setTimeout(() => {
      if (!this._thresholdDrag) return;
      this._thresholdDrag.unlocked = true;
      group.classList.remove('threshold-holding');
      group.classList.add('threshold-unlocked');
    }, 1000);
  }

  _onThresholdPointerMove(e) {
    this._syncThresholdContext();
    if (!this._thresholdDrag) return;
    if (this._thresholdDrag.pointerId !== undefined && e.pointerId !== this._thresholdDrag.pointerId) return;
    e.preventDefault();
    e.stopPropagation();
    if (!this._thresholdDrag.unlocked) return;

    const { type, context, scale, group, svgEl } = this._thresholdDrag;
    const svgY = this._clientToSvgY(e.clientY, svgEl);
    let price = this._svgYToPrice(svgY, scale);
    let value;
    if (context.relative || scale.direction) {
      const { min, max, step } = this._sliderLimits(`${type}_price_threshold`);
      const requested = context.relative ? (type === 'charge' ? context.max - price : price - context.min) : price;
      const index = Math.round((requested - min) / step);
      const valueAt = index => Math.round(Math.max(min, Math.min(max, min + index * step)) * 1e10) / 1e10;
      value = valueAt(index);
      const cutoff = this._thresholdCutoff(type, value, context);
      price = this._thresholdChartPrice(type, cutoff, context, scale);
      if (price === null) {
        // If snapping crossed a plot bound, try the step on the other side of the pointer.
        const belowPlot = cutoff < scale.scaleMin;
        const reversed = context.relative && type === 'charge';
        value = valueAt(index + (belowPlot !== reversed ? 1 : -1));
        price = this._thresholdChartPrice(type, this._thresholdCutoff(type, value, context), context, scale);
        if (price === null) return;
      }
    } else {
      price = Math.round(price / scale.step) * scale.step;
      price = Math.max(scale.scaleMin, Math.min(scale.scaleMax, price));
      value = price;
    }
    this._thresholdDrag.price = price;
    this._thresholdDrag.value = value;

    // Update line and label position in DOM
    const yPos = scale.padT + scale.plotH - ((price - scale.scaleMin) / scale.scaleRange) * scale.plotH;
    const lines = group.querySelectorAll('line');
    lines.forEach(l => { l.setAttribute('y1', yPos); l.setAttribute('y2', yPos); });
    const label = group.querySelector('text');
    if (label) {
      label.setAttribute('y', yPos + 3.5);
      // Keep Lit's marker so the next render can still update this label.
      if (label.lastChild?.nodeType === 3) label.lastChild.nodeValue = String(Math.round(price * 10) / 10);
    }
  }

  _onThresholdTouchMove(e) {
    if (!this._thresholdDrag) return;
    if (e.cancelable) e.preventDefault();
    e.stopPropagation();
  }

  _onThresholdPointerUp(e) {
    if (!this._thresholdDrag) return;
    if (this._thresholdDrag.pointerId !== undefined && e.pointerId !== this._thresholdDrag.pointerId) return;
    e.preventDefault();
    e.stopPropagation();
    this._finishThresholdDrag(e.type !== 'pointercancel');
  }

  _renderHourChips({ key, selected, activeClass = 'blocked', onClick }) {
    const current = key ? this._hourState(key) : null;
    const edit = this._hourEdits[key];
    const hours = selected ?? (edit ? this._selectedHours(edit) : this._parseHours(current));
    const toggle = onClick ?? (h => this._toggleHour(key, h));
    return html`
      <div class="hour-grid">
        ${HOURS.map(h => html`
          <button
            class="hour-chip ${hours.includes(h) ? activeClass : ''}"
            aria-pressed=${hours.includes(h)}
            ?disabled=${!!key && current === null}
            @click=${() => toggle(h)}
          >${String(h).padStart(2, '0')}</button>
        `)}
      </div>`;
  }

  // ── Controls view ───────────────────────────────────────

  _renderSetpoint({ details = false } = {}) {
    const state = this._state('sensor', 'target_setpoint');
    // HA can change the sensor unit. Calculation attributes always use watts.
    const scale = WATTS_PER_UNIT[state?.attributes?.unit_of_measurement ?? 'W'];
    const value = isNumericState(state?.state) ? Number(state.state) * scale : null;
    const target = Number.isFinite(value) ? value : null;
    const direction = value => value > 0 ? 'charge' : value < 0 ? 'discharge' : 'idle';
    const watts = value => `${value < 0 ? '−' : ''}${Math.abs(value).toLocaleString(undefined, { maximumFractionDigits: 1 })} W`;
    const result = (uncapped = null) => html`
      <div class="setpoint-result" data-direction=${direction(target)}>
        <strong>${target === null ? '—' : watts(target)}${uncapped === null ? '' : ` (${watts(uncapped)})`}</strong>
      </div>`;
    if (!details) return result();

    const rawCalculation = state?.attributes?.calculation;
    const calculation = rawCalculation && { battery_feedback_w: 0, site_load_w: 0, meter_fallback_w: 0, ...rawCalculation };
    const feedbackSource = this._state('switch', 'battery_power_control')?.attributes?.feedback_source;
    const feedbackDetail = feedbackSource === 'grid_and_battery' ? 'Measured grid − battery'
      : feedbackSource === 'battery_only' ? 'Applied grid baseline − battery' : 'Grid source unavailable';
    const terms = [
      ['setting_w', 'Setting', 'Mode power'],
      ['site_load_w', 'Site load', 'Estimated net of battery'],
      ['meter_fallback_w', 'Meter fallback', 'Adjustment while site load is uncertain'],
      ['battery_feedback_w', 'Battery feedback', feedbackDetail],
      ['pv_charge_w', 'PV charge', 'Battery share'],
      ['surplus_w', 'Surplus', '15-minute mean'],
      ['grid_consumer_w', 'Grid consumer', 'After solar surplus'],
    ];
    const valid = target !== null && calculation && [...terms.map(([key]) => key), 'limits_w']
      .every(key => typeof calculation[key] === 'number' && Number.isFinite(calculation[key]));
    const uncapped = valid && calculation.limits_w !== 0 ? terms.reduce((sum, [key]) => sum + calculation[key], 0) : null;
    const gridConsumer = this._state('switch', 'grid_consumer');
    const visibleTerms = terms.filter(([key]) => (!['battery_feedback_w', 'site_load_w', 'meter_fallback_w'].includes(key) || calculation?.[key] !== 0)
      && (key !== 'grid_consumer_w'
        || (gridConsumer?.state === 'on' && this._powerSource('grid_consumer').configured)));

    return html`
      <div class="setpoint-calculation" role="group" aria-label="Grid setpoint calculation">
        ${result(uncapped)}
        ${valid ? html`
          <dl class="calculation-terms">
            ${visibleTerms.map(([key, label, detail]) => html`
              <div class="calculation-term" data-direction=${direction(calculation[key])}>
                <dt>${label}</dt>
                <dd>${calculation[key] > 0 ? '+' : ''}${watts(calculation[key])}</dd>
                <dd class="calculation-detail">${detail}</dd>
              </div>`)}
          </dl>
        ` : html`<div class="calculation-unavailable">Calculation unavailable</div>`}
      </div>`;
  }

  _currentPricesLabel() {
    const sensor = this._state('sensor', 'current_price');
    const unavailable = 'Price unavailable';
    if (!sensor || sensor.state === 'unavailable') return unavailable;
    const attrs = sensor.attributes;
    const format = rate => Number.isFinite(rate) ? `${(rate * 100).toFixed(2)} ct/kWh` : unavailable;
    if (attrs && ('import_price_eur_per_kwh' in attrs || 'export_price_eur_per_kwh' in attrs)) {
      const buy = attrs.import_price_eur_per_kwh;
      const sell = attrs.export_price_eur_per_kwh;
      return buy === sell ? format(buy) : `Buy ${format(buy)} · Sell ${format(sell)}`;
    }
    return sensor.state?.trim() ? format(Number(sensor.state)) : unavailable;
  }

  _renderGxRecovery(status) {
    if (!status || status.migration_pending) return nothing;
    if (status.latched) {
      return html`
        <div class="gx-recovery">
          ${this.hass.user?.is_admin && status.stop_id ? html`
            <button class="mode-btn" ?disabled=${!this._canReleaseGxStop(status.stop_id)}
              @click=${() => this._releaseGxStop(status.stop_id)}>Clear stop to Off</button>
            Choose a mode separately after clearing the stop.
          ` : 'Ask a Home Assistant administrator to clear the safety stop.'}
        </div>`;
    }
    const resume = status.resume_mode;
    if (!CONTROL_MODES.includes(resume) || resume === 'off' || status.mode !== 'off') return nothing;
    return html`
      <div class="gx-recovery">
        <button class="mode-btn" ?disabled=${!this._canResumeGxMode(resume)}
          @click=${() => this._resumeGxMode(resume)}>Resume previous ${MODE_META[resume].label}</button>
        ${this.hass.user?.is_admin
          ? 'Choosing an active mode ends this one-time offer.'
          : 'Ask a Home Assistant administrator to resume.'}
        ${resume === 'auto' ? RESUME_AUTO_HELP : nothing}
      </div>`;
  }

  _renderModeSection(showStatus = false) {
    const mode = this._val('select', 'control_mode');
    const status = this._gxStatus;

    return html`
      <!-- Mode & Status -->
      ${this._renderSection('Mode', 'mdi:cog', html`
        ${this._renderGxRecovery(status)}
        <div class="mode-group">
          ${CONTROL_MODES.map(m => {
            const meta = MODE_META[m];
            return html`
              <button
                class="mode-btn ${mode === m ? 'active' : ''}"
                data-mode=${m}
                ?disabled=${!this._canSelectMode(m)}
                aria-pressed=${mode === m}
                @click=${() => this._selectMode(m)}
                title=${meta.label}
              >
                <ha-icon .icon=${meta.icon}></ha-icon>
                <span class="mode-label">${meta.label}</span>
              </button>`;
          })}
        </div>
        ${showStatus ? html`<div class="status-row">
          <div class="status-item">
            <ha-icon icon="mdi:currency-eur"></ha-icon>
            <span>${this._currentPricesLabel()}</span>
          </div>
        </div>
        ` : nothing}
      `, 'control_mode')}`;
  }

  _renderGxConnection() {
    const connected = this._gxStatus?.connected;
    const [label, icon] = connected === true ? ['GX online', 'mdi:lan-connect']
      : connected === false ? ['GX offline', 'mdi:lan-disconnect']
      : ['GX status unavailable', 'mdi:lan-pending'];
    return html`<ha-icon class="gx-connection" data-connected=${connected ?? nothing}
      .icon=${icon} role="img" aria-label=${label} title=${label}></ha-icon>`;
  }

  _gxMessages() {
    const status = this._gxStatus;
    const errors = [], warnings = [];
    if (!status) {
      warnings.push(['Control unavailable', 'GX status unavailable']);
      return { errors, warnings };
    }
    const cleanup = status.cleanup?.filter(key => Object.hasOwn(GX_TARGETS, key)).map(key => GX_TARGETS[key]) || [];
    const stopReason = status.latched ? gxMessage(status.reason) : null;
    const blocker = status.blocker ? gxMessage(status.blocker)
      : status.conflicts?.length ? gxMessage(status.conflicts.join(', '))
      : gxFirstModeBlocked(status) ? gxUnavailable(status.required_unavailable) : null;
    const blocked = !status.connected || !!blocker || status.latched || status.conflict
      || status.migration_pending || status.cleanup?.length > 0;
    const repair = status.migration_pending ? 'Complete GX setup in Repairs'
      : status.conflict ? 'Review GX control conflict in Repairs'
      : CONTROL_MODES.includes(status.resume_mode) && status.resume_mode !== 'off' ? 'Review previous mode in Repairs' : null;

    if (stopReason) errors.push(['Safety stop', stopReason]);
    if (status.migration_pending) {
      warnings.push(['GX setup required', 'Complete setup before selecting an active mode.']);
    } else if (blocker && blocker !== stopReason) {
      errors.push(['Current blocker', blocker]);
    } else if (!status.connected && !stopReason) {
      errors.push(['Current blocker', 'GX disconnected']);
    } else if (status.conflict && !stopReason) {
      errors.push(['Current blocker', 'GX control conflict']);
    } else if (!blocked && !CONTROL_MODES.includes(status.mode)) {
      warnings.push(['Control unavailable', 'The current mode is unknown.']);
    }
    if (status.cleanup?.length) warnings.push(['Pending cleanup', cleanup.join(', ') || 'Details unavailable']);
    if (status.warnings) {
      for (const [key, label] of Object.entries(GX_TARGETS)) {
        if (status.warnings[key]) warnings.push([label, gxMessage(status.warnings[key])]);
      }
    }
    if (repair && !status.migration_pending && !status.conflict) {
      warnings.push(['Previous mode available', MODE_META[status.resume_mode].label]);
    }
    return { errors, warnings, repair, blocked, off: !blocked && status.mode === 'off' };
  }

  _renderGxTargets(status) {
    return html`
      <div class="gx-targets">
        <table aria-label="GX targets and latest commands">
          <thead>
            <tr><th>Command</th><th>Requested</th><th>Effective</th><th>Observed</th></tr>
          </thead>
          <tbody>
            ${Object.entries(GX_TARGETS).map(([key, label]) => {
              const command = status.commands?.[key];
              const state = GX_COMMAND_STATES.includes(command?.state) ? command.state : '—';
              const observed = status.observed?.[key];
              const time = gxAge(status.ages?.[key]);
              return html`
                <tr>
                  <th scope="row">${label}<span>${state}</span></th>
                  <td>${gxTarget(key, command?.requested)}</td>
                  <td>${gxTarget(key, command?.value)}</td>
                  <td>
                    ${Number.isFinite(observed) ? gxTarget(key, observed) : gxState(status.capabilities?.[key])}
                    ${time ? html`<span>· ${time}</span>` : nothing}
                  </td>
                </tr>`;
            })}
          </tbody>
        </table>
      </div>
      <small>Confirmed means the GX reported a matching value. Actual power can differ.</small>`;
  }

  _renderGxEvidence() {
    const status = this._gxStatus;
    if (!status) return nothing;
    const failed = status.latched && status.last_watchdog?.command;
    const age = gxAge((Date.now() - Date.parse(status.last_communication)) / 1000);
    const measured = ['soc', 'grid_power', 'battery_power'];
    const unavailable = Object.keys(GX_CAPABILITIES).filter(key => !measured.includes(key)
      && status.capabilities?.[key] && !['valid', 'inactive'].includes(status.capabilities[key]));
    const reading = key => {
      const value = status.measured?.[key];
      const time = gxAge(status.ages?.[key]);
      return html`<div>
        <dt>${GX_CAPABILITIES[key]}</dt>
        <dd>${Number.isFinite(value) ? `${value}${key === 'soc' ? '%' : ' W'}` : gxState(status.capabilities?.[key])}${time ? ` · ${time}` : ''}</dd>
      </div>`;
    };
    return html`
      <details class="fold" data-fold="gx" ?open=${this._folds.gx}>
        <summary><ha-icon icon="mdi:access-point"></ha-icon>GX status</summary>
        ${failed?.role === 'ram' && GX_COMMAND_STATES.includes(failed.state) ? html`
          <div>At stop · RAM ${failed.state} · Requested ${gxTarget('ram', failed.requested)}
            · Effective ${gxTarget('ram', failed.value)} · Observed ${gxTarget('ram', failed.observation?.value)}</div>
        ` : nothing}
        ${this._renderGxTargets(status)}
        <dl class="gx-readings">
          <div><dt>Last communication</dt><dd>${age ? `${age} ago` : 'unavailable'}</dd></div>
          ${measured.map(reading)}
        </dl>
        ${unavailable.length ? html`
          <details>
            <summary>Unavailable capabilities (${unavailable.length})</summary>
            <dl class="gx-readings">${unavailable.map(reading)}</dl>
          </details>` : nothing}
      </details>
    `;
  }

  _renderOverviewView() {
    return html`
      ${this._renderModeSection(true)}
      <div class="section">
        <div class="section-header setpoint-header">
          <ha-icon icon="mdi:transmission-tower"></ha-icon>
          ${this._renderHelpLabel('Grid Setpoint', 'target_setpoint', 'section-title')}
          ${this._renderSetpoint()}
        </div>
      </div>
      ${this._renderSection('Settings', 'mdi:cog', html`
        ${this._renderTogglePair([
          { label: 'Charge Allowed', key: 'charge_allowed' },
          { label: 'Discharge Allowed', key: 'discharge_allowed' },
        ])}
        <div class="overview-toggle-row">
          ${this._renderBatteryPowerControl(false)}
          <div>${this._renderGridConsumer()}</div>
        </div>
      `)}
      ${this._renderGxEvidence()}`;
  }

  _renderControlsView() {
    const grid = this._powerSource('measured_grid_import_limit');
    const feedIn = this._val('switch', 'grid_feed_in_control') === 'on';
    const relative = this._relativeAutoMode();
    const relativeUnavailable = !['on', 'off'].includes(this._val('switch', 'relative_auto_mode'));
    return html`
      ${this._renderModeSection()}

      <!-- Charge / Discharge -->
      ${this._renderSection('Charge / Discharge', 'mdi:battery-charging', html`
        ${this._renderTogglePair([
          { label: 'Charge Allowed', key: 'charge_allowed' },
          { label: 'Discharge Allowed', key: 'discharge_allowed' },
        ])}
        ${this._renderBatteryPowerControl()}
        ${this._renderGridConsumer()}
        ${this._renderSlider('Charge Power', 'charge_power', ' W')}
        ${this._renderSlider('Discharge Power', 'discharge_power', ' W')}
        ${this._renderSlider('PV Charging Battery Share', 'pv_charging_battery_share', ' %')}
      `)}

      <!-- Battery Limits -->
      ${this._renderSection('Battery Limits', 'mdi:battery-medium', html`
        ${this._renderSlider('Min SOC', 'min_soc', '%')}
        ${this._renderSlider('Max SOC', 'max_soc', '%')}
        ${this._renderSlider('SOC Hysteresis', 'soc_hysteresis', '%')}
      `)}

      <!-- Grid Settings -->
      ${this._renderSection('Grid Settings', 'mdi:transmission-tower', html`
        ${this._renderSlider('Idle Setpoint', 'idle_setpoint', ' W')}
        ${this._renderSlider('Min Grid Setpoint', 'min_grid_setpoint', ' W')}
        ${this._renderSlider('Max Grid Setpoint', 'max_grid_setpoint', ' W')}
        ${this._renderToggle('Measured Grid Import Limit', 'measured_grid_import_limit', grid.disabled,
          grid.disabled ? 'Switch unavailable. Check the grid power source in the integration settings.' : '', grid.source)}
      `)}

      <!-- Keep automatic scheduling settings available in every control mode. -->
      ${this._renderSection('Auto Mode', 'mdi:auto-fix', html`
        <div class="auto-mode-toggles">
          <div class="control-row toggle-row relative-mode-toggle">
            ${this._renderHelpLabel('Absolute', 'absolute_auto_mode')}
            <span class="toggle-tooltip"
              title=${relativeUnavailable ? 'Relative Auto Mode switch is unavailable; absolute price settings are shown.' : nothing}
              tabindex=${relativeUnavailable ? '0' : nothing}
              role=${relativeUnavailable ? 'group' : nothing}
              aria-label=${relativeUnavailable ? 'Relative Auto Mode switch is unavailable; absolute price settings are shown.' : nothing}>
              <ha-switch aria-label="Relative Auto Mode"
                .checked=${live(relative)}
                .disabled=${relativeUnavailable}
                @change=${e => this._changeSwitch('relative_auto_mode', e.currentTarget)}
              ></ha-switch>
            </span>
            ${this._renderHelpLabel('Relative', 'relative_auto_mode')}
          </div>
        </div>
        ${this._renderSlider('Charge Duration', 'cheapest_hours_auto_charge', ' h')}
        ${this._renderSlider('Discharge Duration', 'expensive_hours_auto_discharge', ' h')}
        ${this._renderSlider(this._priceThresholdLabel('charge'), 'charge_price_threshold', ' ct/kWh')}
        ${this._renderSlider(this._priceThresholdLabel('discharge'), 'discharge_price_threshold', ' ct/kWh')}
      `)}

      ${this._renderSection('Price formulas', 'mdi:currency-eur', html`
        ${this._renderPriceFormulaField('buy_price', 'Import price formula')}
        ${this._renderPriceFormulaField('sell_price', 'Export price formula')}
      `, 'price_formulas')}

      <!-- Grid Feed-in -->
      ${this._renderSection('Grid Feed-in', 'mdi:solar-power', html`
        ${this._renderTogglePair([
          { label: 'Feed-in Control', key: 'grid_feed_in_control' },
          { label: 'Control DC Coupled Feed In', key: 'control_dc_coupled_feed_in' },
        ])}
        ${feedIn ? html`
          ${this._renderSlider('Price Threshold', 'grid_feed_in_price_threshold', ' ct/kWh')}
          ${this._renderSlider('Default Max Feed-in', 'default_max_grid_feed_in', ' W')}
          ${this._renderSlider('Reduced Max Feed-in', 'reduced_max_grid_feed_in', ' W')}
        ` : nothing}
      `)}

      <!-- Blocked Hours -->
      ${this._renderSection('Blocked Hours', 'mdi:clock-alert', html`
        <div class="blocked-group">
          ${this._renderHelpLabel('Charging', 'blocked_charging_hours', 'blocked-label')}
          ${this._renderHourChips({ key: 'blocked_charging_hours' })}
        </div>
        <div class="blocked-group">
          ${this._renderHelpLabel('Discharging', 'blocked_discharging_hours', 'blocked-label')}
          ${this._renderHourChips({ key: 'blocked_discharging_hours' })}
        </div>
      `)}

      <!-- Replan Hours -->
      ${this._renderSection('Replan Hours', 'mdi:calendar-refresh', html`
        <div class="blocked-group">
          ${this._renderHelpLabel('Recalculation Hours', 'replan_hours', 'blocked-label')}
          ${this._renderHourChips({ key: 'replan_hours', activeClass: 'replan' })}
        </div>
      `)}

      <!-- Action buttons -->
      <div class="actions">
        <button class="action-btn primary"
          @click=${() => this._pressButton('recalculate_schedule')}>
          <ha-icon icon="mdi:refresh"></ha-icon>
          Recalculate
        </button>
        <button class="action-btn"
          @click=${() => this._callService('victron_charge_control', 'clear_schedule', {})}>
          <ha-icon icon="mdi:delete-outline"></ha-icon>
          Clear Schedule
        </button>
        ${this._renderHelpIcon('Schedule actions', 'schedule_actions')}
      </div>`;
  }

  // ── Shared chart renderer ────────────────────────────────

  _renderPriceChart(enrichedPlan, { chargeThreshold = null, dischargeThreshold = null,
    thresholdContext, scale = null, chartId = 'today', direction, priceKey = 'price' } = {}) {
    enrichedPlan = normalizePlan(enrichedPlan);
    const prices = enrichedPlan.map(entry => entry[priceKey]).filter(Number.isFinite);
    if (!direction && !prices.length) return null;
    this._chartPeriods[chartId] = enrichedPlan;
    const groups = this._planHourGroups(enrichedPlan);
    const details = group => this._hourPriceDetails(group, direction !== undefined);
    const patternSuffix = direction ? `-${chartId}` : '';

    scale ??= this._priceChartScale(prices);
    const { scaleMin = -1, scaleMax = 1 } = scale ?? {};
    const scaleRange = scaleMax - scaleMin || 1;

    const now = Date.now();

    // SVG dimensions
    const chartW = 600;
    const chartH = direction ? 210 : 280;
    const padL = 50;
    const padR = 40;
    const padT = 38;
    const padB = 30;
    const plotW = chartW - padL - padR;
    const plotH = chartH - padT - padB;
    const barCount = enrichedPlan.length;
    const timelineStart = enrichedPlan[0].start, timelineEnd = enrichedPlan.at(-1).end;
    const timed = Number.isFinite(timelineStart) && timelineEnd > timelineStart;
    const columnX = i => padL + (timed ? (enrichedPlan[i].start - timelineStart) / (timelineEnd - timelineStart) : i / barCount) * plotW;
    const columnW = i => timed ? (enrichedPlan[i].end - enrichedPlan[i].start) / (timelineEnd - timelineStart) * plotW : plotW / barCount;

    const yPos = (price) => padT + plotH - ((price - scaleMin) / scaleRange) * plotH;
    const zeroInRange = scale && scaleMin <= 0 && scaleMax >= 0;
    const chargePrice = this._thresholdChartPrice('charge', chargeThreshold, thresholdContext, scale);
    const dischargePrice = this._thresholdChartPrice('discharge', dischargeThreshold, thresholdContext, scale);

    const tickCount = direction ? 4 : 5;
    const yTicks = Array.from({ length: scale ? tickCount + 1 : 0 }, (_, i) => {
      const val = scaleMin + (scaleRange * i) / tickCount;
      return { val: Math.round(val * 10) / 10, y: yPos(scaleMin + (scaleRange * i) / tickCount) };
    });

    return svg`
      <svg class="plan-chart" viewBox="0 0 ${chartW} ${chartH}" preserveAspectRatio="xMidYMid meet">
        ${this._renderPlanPatterns(patternSuffix)}

        <!-- Grid lines -->
        ${yTicks.map(t => svg`
          <line x1="${padL}" y1="${t.y}" x2="${chartW - padR}" y2="${t.y}"
            stroke="var(--vcc-border, #e0e0e0)" stroke-width="0.5"
            stroke-dasharray="${t.val === 0 ? 'none' : '4,3'}" />
        `)}

        <!-- Zero line (bold) -->
        ${zeroInRange ? svg`
          <line x1="${padL}" y1="${yPos(0)}" x2="${chartW - padR}" y2="${yPos(0)}"
            stroke="var(--vcc-text2, #757575)" stroke-width="1" />
        ` : nothing}

        <!-- Bars -->
        ${enrichedPlan.map((entry, i) => {
          const price = entry[priceKey];
          if (!Number.isFinite(price)) return nothing;
          const colX = columnX(i);
          const colW = columnW(i);
          const { x, w } = this._planBarGeometry(entry, colX, colW);
          const barTop = yPos(price);
          const barBase = zeroInRange ? yPos(0) : padT + plotH;
          const barH = Math.abs(barTop - barBase) || (direction ? 2 : 1);
          const barY = direction && price === 0 ? barBase - barH : Math.min(barTop, barBase);
          const isPast = Number.isFinite(entry.end) && entry.end <= now;
          const isCurrent = entry.start <= now && now < entry.end;
          return svg`
            <g pointer-events="none">
              ${this._renderPlanBar(entry, { x, w, colX, colW, padT, plotH, barY, barH, isPast, isCurrent,
                price, direction, patternSuffix })}
            </g>
          `;
        })}

        ${groups.map(group => this._renderHourTarget(group, chartId, {
          x: timed ? padL + (group.start - timelineStart) / (timelineEnd - timelineStart) * plotW : columnX(group.index),
          width: timed ? 3600000 / (timelineEnd - timelineStart) * plotW : columnW(group.index),
          top: padT, height: plotH,
        }, details(group), !direction))}

        <!-- Y-axis labels -->
        ${yTicks.map(t => svg`
          <text x="${padL - 6}" y="${t.y + 3.5}" text-anchor="end"
            class="plan-axis-label">${t.val}</text>
        `)}

        <!-- Charge threshold line (interactive) -->
        ${direction !== 'discharge' && chargePrice !== null ? (() => {
          const chargeStep = this._state('number', 'charge_price_threshold')?.attributes?.step ?? 0.01;
          const chargeScale = { scaleMin, scaleMax, scaleRange, padT, plotH, padL, padR, chartW, step: chargeStep, direction };
          return svg`
          <g class="threshold-line-group" data-type="charge"
            @pointerdown=${(e) => this._onThresholdPointerDown(e, 'charge', chargeScale)}>
            <line x1="${padL}" y1="${yPos(chargePrice)}" x2="${chartW - padR}" y2="${yPos(chargePrice)}"
              stroke="transparent" stroke-width="22" class="threshold-hit-area" />
            <line x1="${padL}" y1="${yPos(chargePrice)}" x2="${chartW - padR}" y2="${yPos(chargePrice)}"
              stroke="var(--vcc-success, #4caf50)" stroke-width="1.5" stroke-dasharray="6,4" class="threshold-visible-line" />
            <text x="${chartW - padR + 4}" y="${yPos(chargePrice) + 3.5}" text-anchor="start"
              class="plan-threshold-label" fill="var(--vcc-success, #4caf50)">${Math.round(chargePrice * 10) / 10}</text>
          </g>`;
        })() : nothing}

        <!-- Discharge threshold line (interactive) -->
        ${direction !== 'charge' && dischargePrice !== null ? (() => {
          const dischargeStep = this._state('number', 'discharge_price_threshold')?.attributes?.step ?? 0.01;
          const dischargeScale = { scaleMin, scaleMax, scaleRange, padT, plotH, padL, padR, chartW, step: dischargeStep, direction };
          return svg`
          <g class="threshold-line-group" data-type="discharge"
            @pointerdown=${(e) => this._onThresholdPointerDown(e, 'discharge', dischargeScale)}>
            <line x1="${padL}" y1="${yPos(dischargePrice)}" x2="${chartW - padR}" y2="${yPos(dischargePrice)}"
              stroke="transparent" stroke-width="22" class="threshold-hit-area" />
            <line x1="${padL}" y1="${yPos(dischargePrice)}" x2="${chartW - padR}" y2="${yPos(dischargePrice)}"
              stroke="#ff6600" stroke-width="1.5" stroke-dasharray="6,4" class="threshold-visible-line" />
            <text x="${chartW - padR + 4}" y="${yPos(dischargePrice) + 3.5}" text-anchor="start"
              class="plan-threshold-label" fill="var(--vcc-warning, #ff6600)">${Math.round(dischargePrice * 10) / 10}</text>
          </g>`;
        })() : nothing}

        <!-- Y-axis unit -->
        <text x="${padL + 12}" y="${padT - 14}" text-anchor="end"
          class="plan-axis-unit">ct/kWh</text>

        <!-- X-axis labels (every 2 hours) -->
        ${groups.map(group => {
          const current = group.start <= now && now < group.end;
          if (!current && group.hour % 2 !== 0) return nothing;
          const x = timed ? padL + ((group.start + group.end) / 2 - timelineStart) / (timelineEnd - timelineStart) * plotW
            : columnX(group.index) + columnW(group.index) / 2;
          return svg`
            <text x="${x}" y="${chartH - 6}" text-anchor="middle"
              class="plan-axis-label ${current ? 'plan-current-hour' : ''}"
            >${String(group.hour).padStart(2, '0')}</text>
          `;
        })}

        ${this._renderHourTooltip(chartId, groups, details, direction)}
      </svg>
    `;
  }

  _renderPlanLegendButton() {
    return html`
      <button type="button" class="action-btn plan-legend-btn" aria-haspopup="dialog"
        @click=${() => this.renderRoot.querySelector('.plan-legend-dialog').showModal()}>
        <ha-icon icon="mdi:format-list-bulleted" aria-hidden="true"></ha-icon>
        Legend
      </button>`;
  }

  _renderPlanLegendDialog(chartItems) {
    return html`
      <dialog class="plan-legend-dialog" aria-labelledby="plan-legend-title"
        @click=${e => { if (e.target === e.currentTarget) e.currentTarget.close(); }}>
        <div class="vcc-help-dialog">
          <div class="vcc-help-header">
            <span class="vcc-help-title" id="plan-legend-title">Legend</span>
            <button type="button" class="vcc-help-close" aria-label="Close legend" autofocus
              @click=${e => e.currentTarget.closest('dialog').close()}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="vcc-help-body">
            ${this._renderPlanActionLegend()}
            ${chartItems}
          </div>
        </div>
      </dialog>`;
  }

  _renderPlanActionLegend() {
    return html`
      <div class="plan-legend-item">
        <span class="plan-legend-dot" style="background: var(--vcc-success)"></span>
        <span>Charge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot" style="background: var(--vcc-warning)"></span>
        <span>Discharge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot" style="background: var(--vcc-disabled)"></span>
        <span>Idle</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot" style="background: var(--vcc-pv-charge); opacity: 0.5"></span>
        <span>PV Charge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot plan-legend-dot-hatched" style="--legend-base: var(--vcc-success); --legend-hatch: var(--vcc-blocked-discharging)"></span>
        <span>Charge + Blocked Discharge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot plan-legend-dot-hatched" style="--legend-base: var(--vcc-warning); --legend-hatch: var(--vcc-blocked-charging)"></span>
        <span>Discharge + Blocked Charge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot plan-legend-dot-hatched" style="--legend-base: var(--vcc-blocked-both); --legend-hatch: var(--vcc-bg)"></span>
        <span>Blocked Both</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot plan-legend-dot-current"></span>
        <span>Current</span>
      </div>
    `;
  }

  _renderPlanPatterns(suffix = '') {
    return svg`
      <defs>
        <pattern id="plan-hatch-blocked-charging${suffix}" patternUnits="userSpaceOnUse" width="10" height="10">
          <path d="M-2,12 L12,-2"
            stroke="var(--vcc-blocked-charging, #2e7d32)" stroke-width="1.8" opacity="0.95" />
        </pattern>
        <pattern id="plan-hatch-blocked-discharging${suffix}" patternUnits="userSpaceOnUse" width="10" height="10">
          <path d="M-2,12 L12,-2"
            stroke="var(--vcc-blocked-discharging, #ef6c00)" stroke-width="1.8" opacity="0.95" />
        </pattern>
        <pattern id="plan-hatch-blocked-both${suffix}" patternUnits="userSpaceOnUse" width="10" height="10">
          <path d="M-2,12 L12,-2"
            stroke="var(--vcc-bg, #fff)" stroke-width="1.8" opacity="0.95" />
        </pattern>
      </defs>`;
  }

  _renderPlanBar(entry, { x, w, colX, colW, padT, plotH, barY, barH, isPast, isCurrent,
    price = entry.price, direction, patternSuffix = '' }) {
    const actionColor = (action) => {
      switch (action) {
        case 'charge':              return 'var(--vcc-success, #4caf50)';
        case 'pv_charge':           return 'var(--vcc-pv-charge, #ffb74d)';
        case 'discharge':           return '#ff6600';
        case 'blocked':             return 'var(--vcc-blocked-both, #f44336)';
        default:                    return 'var(--vcc-disabled, #bdbdbd)';
      }
    };

    const blockedOverlayFill = (entry) => {
      if (entry.blockedCharging && entry.blockedDischarging) return `url(#plan-hatch-blocked-both${patternSuffix})`;
      if (entry.blockedCharging) return `url(#plan-hatch-blocked-charging${patternSuffix})`;
      if (entry.blockedDischarging) return `url(#plan-hatch-blocked-discharging${patternSuffix})`;
      return null;
    };

    const action = entry.displayAction || entry.action;
    const matchingAction = !direction || action === direction || action === 'blocked'
      || (direction === 'charge' && action === 'pv_charge');
    const displayAction = matchingAction ? action : 'idle';
    const overlayFill = isPast ? null : blockedOverlayFill(entry);
    const isPvCharge = !isPast && displayAction === 'pv_charge';
    // Price bar stays grey on PV-charge hours; the light-orange background
    // column is the PV indicator (avoids confusion with the orange discharge bar).
    const barFillColor = isPast ? actionColor('idle') : (isPvCharge ? actionColor('idle') : actionColor(displayAction));
    return svg`
      ${isPvCharge ? svg`
        <!-- PV Charge background column (light orange) -->
        <rect class="plan-pv-column"
          x="${colX}" y="${padT}" width="${colW}" height="${plotH}"
          fill="var(--vcc-pv-charge, #ffb74d)" opacity="0.10" rx="1.5"
          pointer-events="none" />
      ` : nothing}
      ${price != null ? svg`<rect class="plan-price-bar"
        x="${x}" y="${barY}" width="${w}" height="${barH}"
        fill="${barFillColor}"
        opacity="${isPast ? 0.35 : (isCurrent ? 1 : 0.7)}"
        rx="1.5"
      />` : nothing}
      ${price != null && overlayFill ? svg`
        <rect
          x="${x}" y="${barY}" width="${w}" height="${barH}"
          fill="${overlayFill}"
          opacity="${isCurrent ? 1 : 0.9}"
          rx="1.5"
        />
      ` : nothing}
      ${isCurrent ? svg`
        <rect x="${x - 1}" y="${padT}" width="${w + 2}" height="${plotH}"
          fill="none" stroke="var(--vcc-accent, #03a9f4)"
          stroke-width="1.5" stroke-dasharray="4,3" rx="2" />
      ` : nothing}
    `;
  }

  _directionalPriceDetails(entry) {
    const format = price => Number.isFinite(price) ? `${price.toFixed(2)} ct/kWh` : 'unavailable';
    return `Import ${format(entry.import_price)} · Export ${format(entry.export_price)}`;
  }

  _hourPriceDetails(group, directional = false) {
    const format = price => price == null ? 'unavailable' : `${Number(price).toFixed(2)} ct/kWh`;
    return group.entries.map(entry => {
      if (directional) {
        const action = entry.displayAction || entry.action;
        const planned = ACTION_META[action]?.label || (action === 'blocked' ? 'Blocked' : 'Idle');
        return `${this._periodLabel(entry)} · ${this._directionalPriceDetails(entry)} · ${planned}`;
      }
      const prices = 'export_price' in entry
        ? `Buy ${format(entry.import_price)} · Sell ${format(entry.export_price)}`
        : `Price: ${format(entry.price)}`;
      return `${this._periodLabel(entry)} · ${prices}`;
    });
  }

  _renderHourTooltip(chartId, groups, details = group => this._hourPriceDetails(group), direction) {
    if (this._pickerBar || this._tooltipBar?.chartId !== chartId) return nothing;
    const group = groups.find(group => group.index === this._tooltipBar.index);
    if (!group) return nothing;
    if (direction) {
      const rate = price => Number.isFinite(price) ? price.toFixed(2) : '—';
      return svg`<foreignObject class="plan-hour-tooltip" x=${group.hour < 12 ? 306 : 54} y="40" width="250" height="136" pointer-events="none" aria-hidden="true">
        ${html`<div class="plan-hour-details plan-price-details">
          <strong>${this._periodLabel(group)} · ct/kWh</strong>
          <table>
            <thead><tr><th>From</th><th>Import</th><th>Export</th><th>Plan</th></tr></thead>
            <tbody>${group.entries.map(entry => {
              const action = entry.displayAction || entry.action;
              const start = `${String(entry.hour).padStart(2, '0')}:${String(entry.minute || 0).padStart(2, '0')}`;
              return html`<tr><td>${start}</td><td>${rate(entry.import_price)}</td><td>${rate(entry.export_price)}</td><td>${ACTION_META[action]?.label || (action === 'blocked' ? 'Blocked' : 'Idle')}</td></tr>`;
            })}</tbody>
          </table>
        </div>`}
      </foreignObject>`;
    }
    return svg`<foreignObject class="plan-hour-tooltip" x="56" y="40" width="488" height="210" pointer-events="none" aria-hidden="true">
      ${html`<div class="plan-hour-details">
        <strong>${this._periodLabel(group)}</strong>
        ${details(group).map(detail => html`<div>${detail}</div>`)}
      </div>`}
    </foreignObject>`;
  }

  _renderHourTarget(group, chartId, { x, width, top, height }, details = this._hourPriceDetails(group), nativeTitle = true) {
    const show = () => {
      if (this._pickerBar) return;
      clearTimeout(this._tooltipHideTimer);
      this._tooltipHideTimer = null;
      this._tooltipBar = { chartId, index: group.index };
      this.requestUpdate();
    };
    const hide = () => {
      if (this._tooltipBar?.chartId !== chartId || this._tooltipBar.index !== group.index) return;
      this._tooltipBar = null;
      this.requestUpdate();
    };
    const detailLabel = details.join(' · ');
    const editable = group.entries.some(entry => this._editablePeriod(entry, group));
    return svg`<g class="plan-bar-group" tabindex="0" role=${editable ? 'button' : 'img'}
      data-past=${group.end <= Date.now() ? 'true' : 'false'} data-readonly=${String(!editable)}
      aria-label=${`${this._periodLabel(group)} · ${editable ? 'Click for information; hold, right-click or press Enter or Space to choose intervals and action' : 'No editable price intervals'} · ${detailLabel}`}
      @mouseenter=${show} @focus=${show} @mouseleave=${hide} @blur=${hide}
      @keydown=${e => this._onBarKeyDown(e, chartId, group.index)}
      @click=${e => this._onBarClick(e, chartId, group.index)}
      @contextmenu=${e => this._onBarContextMenu(e, chartId, group.index)}
      @pointerdown=${e => this._onBarPointerDown(e, chartId, group.index)}
      @pointermove=${e => this._onBarPointerMove(e)} @pointerup=${e => this._onBarPointerUp(e)}
      @pointercancel=${e => this._onBarPointerUp(e)} @pointerleave=${e => this._onBarPointerUp(e)}>
      <rect class="plan-bar-hit" x=${x} y=${top} width=${width} height=${height} fill="transparent" pointer-events="all" />
      ${nativeTitle ? svg`<title>${this._periodLabel(group)} · ${detailLabel}${editable ? ' · Click for information; hold or right-click to choose intervals and action' : ''}</title>` : nothing}
    </g>`;
  }

  _pickerRows(group) {
    const quarterFeed = group.entries.some(entry => entry.end - entry.start === 900000)
      && group.entries.every(entry => !Number.isFinite(entry.start) || (entry.start - group.start) % 900000 === 0);
    const rows = quarterFeed ? [0, 1, 2, 3].map(index => {
      const start = group.start + index * 900000;
      return group.entries.find(entry => entry.start === start) || { start, end: start + 900000, price: null };
    }).filter((entry, index, rows) => !rows.slice(0, index).some(previous => previous.end > entry.start)) : group.entries;
    // The exact service cannot independently edit the part of a source interval outside this hour.
    return rows.map(row => row.start < group.start || row.end > group.end
      ? { start: Math.max(row.start, group.start), end: Math.min(row.end, group.end), price: null, unavailableReason: 'Source interval spans another hour' }
      : row);
  }

  _currentPickerPeriod(row) {
    const picker = this._pickerBar;
    if (!picker) return null;
    const entry = this._chartPeriods[picker.chartId]?.find(entry => this._periodIdentity(entry) === this._periodIdentity(row));
    if (!entry || !this._editablePeriod(entry, picker.group)) return null;
    const planEntity = this._state('sensor', 'charge_plan');
    const published = planEntity?.attributes?.plan;
    if (!planEntity?.state || ['unknown', 'unavailable'].includes(planEntity.state) || !Array.isArray(published)) return null;
    const source = normalizePlan(published).find(period => this._periodIdentity(period) === this._periodIdentity(row));
    if (!source || !this._editablePeriod(source, picker.group)) return null;
    return entry;
  }

  _togglePickerPeriod(row) {
    if (this._pickerApplying || !this._currentPickerPeriod(row)) return;
    const key = this._periodIdentity(row), selected = this._pickerBar.selected;
    if (selected.has(key)) selected.delete(key); else selected.add(key);
    this.requestUpdate();
  }

  async _applyPickerAction(action) {
    const picker = this._pickerBar;
    if (!picker || this._pickerApplying || !['charge', 'pv_charge', 'discharge', 'idle'].includes(action)) return;
    const selected = picker.rows.filter(row => picker.selected.has(this._periodIdentity(row)));
    if (!selected.length) return;
    const entries = selected.map(row => this._currentPickerPeriod(row)).filter(Boolean);
    this._pickerApplying = true;
    picker.result = '';
    this.requestUpdate();
    const outcomes = await Promise.all(entries.map(entry => this._setPlanSlotAction(entry, action)));
    this._pickerApplying = false;
    if (this._pickerBar !== picker) { this.requestUpdate(); return; }
    const applied = outcomes.filter(Boolean).length;
    if (applied === selected.length) { this._closePicker(); return; }
    // Clear selection after a partial result so successful siblings cannot be reapplied accidentally.
    picker.selected.clear();
    picker.result = `${applied} of ${selected.length} intervals updated. ${selected.length - entries.length} unavailable; ${outcomes.filter(result => !result).length} failed. Select available intervals to try again.`;
    this.requestUpdate();
  }

  _renderPlanPicker() {
    const picker = this._pickerBar;
    if (!picker) return nothing;
    const directional = /^(today|tomorrow)-(charge|discharge)$/.test(picker.chartId);
    const selected = picker.rows.filter(row => picker.selected.has(this._periodIdentity(row)) && this._currentPickerPeriod(row)).length;
    return html`<div class="vcc-help-overlay" role="presentation"
      @click=${e => { if (e.target === e.currentTarget) this._closePicker(); }}>
      <div class="vcc-help-dialog plan-picker" role="dialog" aria-modal="true" aria-labelledby="plan-picker-title">
        <div class="vcc-help-header">
          <span class="vcc-help-title" id="plan-picker-title">${this._periodLabel(picker.group)}</span>
          <button type="button" class="vcc-help-close" aria-label="Close hour picker" @click=${() => this._closePicker()}>✕</button>
        </div>
        <div class="plan-picker-periods" aria-label="Intervals to change">
          ${picker.rows.map(row => {
            const entry = this._currentPickerPeriod(row), available = !!entry;
            const label = row.end - row.start === 900000 ? forecastTime(row.start, this._planTimeZone()) : this._periodLabel(row);
            const reason = row.unavailableReason || (row.end <= Date.now() ? 'Past' : row.price == null ? 'Price unavailable' : 'Interval changed or unavailable');
            const prices = available && (directional ? this._directionalPriceDetails(entry) : `${Number(entry.price).toFixed(2)} ct/kWh`);
            const detail = available ? `${prices} · ${ACTION_META[entry.displayAction || entry.action]?.label || 'Idle'}` : reason;
            return html`<button type="button" class="plan-picker-period" aria-pressed=${String(available && picker.selected.has(this._periodIdentity(row)))}
              ?disabled=${!available || this._pickerApplying} @click=${() => this._togglePickerPeriod(row)}>
              <strong>${label}</strong><span>${detail}</span>
            </button>`;
          })}
        </div>
        <div class="plan-picker-actions" aria-label="Apply action to selected intervals">
          ${['charge', 'pv_charge', 'discharge', 'idle'].map(action => html`<button type="button" class="plan-picker-btn"
            data-action=${action} ?disabled=${!selected || this._pickerApplying} @click=${() => this._applyPickerAction(action)}>${ACTION_META[action].label}</button>`)}
        </div>
        ${this._pickerApplying || picker.result ? html`<div role="status" aria-live="polite">${this._pickerApplying ? 'Applying selected intervals…' : picker.result}</div>` : nothing}
        ${this._lastServiceError ? html`<div class="warning">Service call failed: ${this._lastServiceError.message}</div>` : nothing}
      </div>
    </div>`;
  }

  _onPickerKeyDown(e) {
    if (!this._pickerBar) return;
    if (e.key === 'Escape' || e.key === 'Esc') { e.preventDefault(); this._closePicker(); }
    if (e.key !== 'Tab') return;
    const buttons = [...(this.renderRoot?.querySelectorAll('.plan-picker button:not([disabled])') || [])];
    if (!buttons.length) return;
    const index = buttons.indexOf(this.renderRoot.activeElement);
    e.preventDefault();
    buttons[(index + (e.shiftKey ? -1 : 1) + buttons.length) % buttons.length].focus();
  }

  _onBarKeyDown(e, chartId, index) {
    if (e.key === 'Escape') { e.preventDefault(); this._closePicker(); return; }
    if (!['Enter', ' ', 'ContextMenu'].includes(e.key) && !(e.shiftKey && e.key === 'F10')) return;
    e.preventDefault();
    if (e.currentTarget.dataset.past === 'true' || e.currentTarget.dataset.readonly === 'true') return;
    this._openPicker(chartId, index, e.currentTarget);
  }

  _onBarClick(e, chartId, index) {
    if (this._barLongPressFired) {
      this._barLongPressFired = false;
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (chartId === 'history' && this._tooltipBar?.chartId === chartId && this._tooltipBar?.index === index) {
      this._tooltipBar = null;
      if (this._tooltipHideTimer) {
        clearTimeout(this._tooltipHideTimer);
        this._tooltipHideTimer = null;
      }
      this.requestUpdate();
      return;
    }
    this._tooltipBar = { chartId, index };
    if (this._pickerBar) this._closePicker();
    if (this._tooltipHideTimer) clearTimeout(this._tooltipHideTimer);
    this._tooltipHideTimer = setTimeout(() => {
      this._tooltipBar = null;
      this._tooltipHideTimer = null;
      this.requestUpdate();
    }, 10000);
    this.requestUpdate();
  }

  _onBarContextMenu(e, chartId, index) {
    e.preventDefault();
    e.stopPropagation();
    const group = e.currentTarget;
    if (group?.dataset?.past === 'true' || group?.dataset?.readonly === 'true') return;
    this._openPicker(chartId, index, group);
  }

  _onBarPointerDown(e, chartId, index) {
    if (e.button !== undefined && e.button !== 0) return;
    const group = e.currentTarget;
    if (group?.dataset?.past === 'true' || group?.dataset?.readonly === 'true') return;
    this._barLongPressFired = false;
    if (this._barHoldTimer) clearTimeout(this._barHoldTimer);
    this._barHoldStart = { x: e.clientX, y: e.clientY };
    this._barHoldTimer = setTimeout(() => {
      this._barHoldTimer = null;
      this._barLongPressFired = true;
      this._openPicker(chartId, index, group);
    }, 500);
  }

  _onBarPointerUp(e) {
    if (this._barHoldTimer) {
      clearTimeout(this._barHoldTimer);
      this._barHoldTimer = null;
    }
    this._barHoldStart = null;
  }

  _onBarPointerMove(e) {
    if (!this._barHoldStart || !this._barHoldTimer) return;
    const dx = e.clientX - this._barHoldStart.x;
    const dy = e.clientY - this._barHoldStart.y;
    if (dx * dx + dy * dy > 36) {
      clearTimeout(this._barHoldTimer);
      this._barHoldTimer = null;
      this._barHoldStart = null;
    }
  }

  _openPicker(chartId, index, trigger = null) {
    if (this._pickerApplying) return;
    const periods = this._chartPeriods[chartId] || [];
    const group = this._planHourGroups(periods).find(group => group.entries.includes(periods[index]));
    if (!group || !group.entries.some(entry => this._editablePeriod(entry, group))) return;
    if (this._helpOpen) this._closeHelp();
    const rows = this._pickerRows(group);
    this._pickerTrigger = trigger;
    this._pickerBar = { chartId, group, rows, selected: new Set(rows.filter(row => this._editablePeriod(row, group)).map(row => this._periodIdentity(row))) };
    this._tooltipBar = null;
    clearTimeout(this._tooltipHideTimer);
    this._tooltipHideTimer = null;
    window.addEventListener('keydown', this._onPickerKeyDownBound);
    this.requestUpdate();
    this.updateComplete?.then(() => {
      if (this._pickerBar?.group === group) this.renderRoot?.querySelector('.plan-picker-period:not([disabled])')?.focus();
    });
  }

  _closePicker(restoreFocus = true) {
    const trigger = this._pickerTrigger;
    this._pickerTrigger = null;
    this._pickerBar = null;
    window.removeEventListener('keydown', this._onPickerKeyDownBound);
    this.requestUpdate();
    if (restoreFocus) this.updateComplete?.then(() => { if (!this._pickerBar) trigger?.focus(); });
  }

  // ── Help dialog handlers ───────────────────────────────

  _openHelp(topic = null, trigger = null) {
    if (this._helpOpen) return;
    this._closePicker();
    this._helpTopic = topic;
    this._helpTrigger = trigger;
    this._helpOpen = true;
    window.addEventListener('keydown', this._onHelpKeyDownBound);
    this.requestUpdate();
    this.updateComplete.then(() => {
      if (!this._helpOpen) return;
      const closeBtn = this.renderRoot?.querySelector?.('.vcc-help-overlay .vcc-help-close');
      if (closeBtn) closeBtn.focus();
    });
  }

  _closeHelp(restoreFocus = true) {
    if (!this._helpOpen) return;
    this._helpOpen = false;
    this._helpTopic = null;
    const trigger = this._helpTrigger;
    this._helpTrigger = null;
    window.removeEventListener('keydown', this._onHelpKeyDownBound);
    this.requestUpdate();
    if (restoreFocus) this.updateComplete.then(() => {
      if (this._helpOpen) return;
      const helpBtn = trigger?.isConnected ? trigger : this.renderRoot?.querySelector?.('.help-btn');
      if (helpBtn) helpBtn.focus();
    });
  }

  _onHelpKeyDown(e) {
    if (!this._helpOpen) return;
    if (e.key === 'Escape' || e.key === 'Esc') {
      e.preventDefault();
      this._closeHelp();
    } else if (e.key === 'Tab') {
      // The close button is the dialog's only interactive element. Trap both
      // Tab directions here so the underlying settings cannot receive input.
      e.preventDefault();
      this.renderRoot?.querySelector?.('.vcc-help-overlay .vcc-help-close')?.focus();
    }
  }

  // ── Cost statistics view ─────────────────────────────────

  _startOfDay(date) {
    const d = new Date(date);
    d.setHours(0, 0, 0, 0);
    return d;
  }

  _addPeriod(date, period, amount) {
    const d = new Date(date);
    if (period === 'hour') d.setHours(d.getHours() + amount);
    else if (period === 'day') d.setDate(d.getDate() + amount);
    else if (period === 'month') d.setMonth(d.getMonth() + amount);
    return d;
  }

  _addCostRangePeriods(date, range, amount) {
    const d = new Date(date);
    if (range === 'week') d.setDate(d.getDate() + amount * 7);
    else if (range === 'month') d.setMonth(d.getMonth() + amount);
    else if (range === 'year') d.setFullYear(d.getFullYear() + amount);
    else d.setDate(d.getDate() + amount);
    return d;
  }

  _getCurrentCostPeriodStart(range, now = new Date()) {
    if (range === 'week') {
      const start = this._startOfDay(now);
      const mondayOffset = (start.getDay() + 6) % 7;
      start.setDate(start.getDate() - mondayOffset);
      return start;
    }
    if (range === 'month') return new Date(now.getFullYear(), now.getMonth(), 1);
    if (range === 'year') return new Date(now.getFullYear(), 0, 1);
    return this._startOfDay(now);
  }

  _getCostRangeWindow(range) {
    const now = new Date();
    const offset = this._costRangeOffsets?.[range] ?? 0;
    const currentStart = this._getCurrentCostPeriodStart(range, now);
    const start = this._addCostRangePeriods(currentStart, range, offset);
    const periodEnd = this._addCostRangePeriods(start, range, 1);
    return {
      start,
      end: offset === 0 ? now : periodEnd,
      queryStart: this._addPeriod(start, COST_RANGES[range].period, -1),
      period: COST_RANGES[range].period,
      range,
      offset,
    };
  }

  _costRefreshBucket(range) {
    const now = new Date();
    const offset = this._costRangeOffsets?.[range] ?? 0;
    if (offset < 0) return 'archive';
    if (range === 'year') return `${now.getFullYear()}-${now.getMonth()}`;
    if (range === 'month' || range === 'week') return now.toISOString().slice(0, 10);
    return `${now.toISOString().slice(0, 13)}:${Math.floor(now.getMinutes() / 5)}`;
  }

  _costStatsKey(range) {
    const isEnergy = this._costMode === 'energy';
    const ids = isEnergy
      ? [this._eid('sensor', 'grid_energy_import'), this._eid('sensor', 'grid_energy_export')]
      : [this._eid('sensor', 'grid_energy_cost'), this._eid('sensor', 'grid_energy_revenue')];
    const window = this._getCostRangeWindow(range);
    const endKey = window.offset === 0 ? 'current' : window.end.getTime();
    return `${this._costMode}|${range}|${window.period}|${window.offset}|${window.start.getTime()}|${endKey}|${this._costRefreshBucket(range)}|${ids.join(',')}`;
  }

  _setCostRange(range) {
    if (!COST_RANGES[range]) return;
    if (this._costRange === range) {
      const currentOffset = this._costRangeOffsets?.[range] ?? 0;
      if (currentOffset === 0) return;
      this._costRangeOffsets = { ...this._costRangeOffsets, [range]: 0 };
      this._costStatsState = { status: 'idle', key: null, points: [], error: null };
      this.requestUpdate();
      return;
    }
    this._costRange = range;
    this._costRangeOffsets = { ...this._costRangeOffsets, [range]: 0 };
    this._costStatsState = { status: 'idle', key: null, points: [], error: null };
    this.requestUpdate();
  }

  _setCostMode(mode) {
    if (this._costMode === mode) return;
    this._costMode = mode;
    this._costStatsState = { status: 'idle', key: null, points: [], error: null };
    this.requestUpdate();
  }

  _shiftCostPeriod(amount) {
    const range = COST_RANGES[this._costRange] ? this._costRange : 'day';
    const currentOffset = this._costRangeOffsets?.[range] ?? 0;
    const nextOffset = Math.min(0, currentOffset + amount);
    if (nextOffset === currentOffset) return;
    this._costRangeOffsets = { ...this._costRangeOffsets, [range]: nextOffset };
    this._costStatsState = { status: 'idle', key: null, points: [], error: null };
    this.requestUpdate();
  }

  _formatCostPeriodLabel(range) {
    const window = this._getCostRangeWindow(range);
    const date = window.start;
    if (range === 'year') return date.toLocaleDateString(undefined, { year: 'numeric' });
    if (range === 'month') return date.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
    if (range === 'week') {
      const end = this._addPeriod(window.start, 'day', 6);
      return `${this._formatCostDayMonth(window.start)} - ${this._formatCostDayMonth(end)}, ${end.getFullYear()}`;
    }
    return `${date.toLocaleDateString(undefined, { weekday: 'short' })}, ${this._formatCostDayMonth(date)} ${date.getFullYear()}`;
  }

  _formatCostDayMonth(date) {
    const month = date.toLocaleDateString(undefined, { month: 'long' });
    return `${date.getDate()}. ${month}`;
  }

  _refreshCostStats() {
    this._costStatsState = { status: 'idle', key: null, points: [], error: null };
    this.requestUpdate();
  }

  _ensureCostStatsLoaded() {
    const range = COST_RANGES[this._costRange] ? this._costRange : 'day';
    const key = this._costStatsKey(range);
    if (this._costStatsState.key === key && this._costStatsState.status !== 'idle') return;

    const window = this._getCostRangeWindow(range);
    const isEnergy = this._costMode === 'energy';
    const entityId1 = isEnergy ? this._eid('sensor', 'grid_energy_import') : this._eid('sensor', 'grid_energy_cost');
    const entityId2 = isEnergy ? this._eid('sensor', 'grid_energy_export') : this._eid('sensor', 'grid_energy_revenue');

    const loading = { status: 'loading', key, points: [], error: null };
    this._costStatsState = loading;
    if (this._tooltipBar?.chartId === 'history') this._tooltipBar = null;
    this.requestUpdate();

    const statsMessage = {
      type: 'recorder/statistics_during_period',
      statistic_ids: [entityId1, entityId2],
      start_time: window.queryStart.toISOString(),
      end_time: window.end.toISOString(),
      period: window.period,
    };

    this._callWS({
      ...statsMessage,
      types: ['change', 'sum'],
    })
      .catch(() => this._costStatsState === loading && this._callWS({
        ...statsMessage,
        types: ['sum'],
      }))
      .then((result) => {
        if (this._costStatsState !== loading) return;
        const points = this._buildCostPoints(result || {}, entityId1, entityId2, window);
        this._costStatsState = {
          status: points.length > 0 ? 'ready' : 'empty',
          key,
          points,
          error: null,
        };
        this.requestUpdate();
      })
      .catch(() => {
        if (this._costStatsState !== loading) return;
        this._costStatsState = {
          status: 'error',
          key,
          points: [],
          error: 'Unable to load cost statistics.',
        };
        this.requestUpdate();
      });
  }

  _statTimeMs(row) {
    const raw = row?.start;
    if (typeof raw === 'number') return raw;
    const parsed = Date.parse(raw);
    return Number.isFinite(parsed) ? parsed : null;
  }

  _numberOrNull(value) {
    const num = Number(value);
    return Number.isFinite(num) ? num : null;
  }

  _buildDeltaMap(rows = [], window) {
    const map = new Map();
    let previousSum = null;
    const sorted = [...rows]
      .map(row => ({ row, startMs: this._statTimeMs(row) }))
      .filter(item => item.startMs !== null)
      .sort((a, b) => a.startMs - b.startMs);

    for (const { row, startMs } of sorted) {
      const sum = this._numberOrNull(row.sum);
      let delta = this._numberOrNull(row.change);
      if (delta === null && sum !== null && previousSum !== null) {
        delta = Math.max(0, sum - previousSum);
      }
      if (sum !== null) previousSum = sum;
      if (startMs < window.start.getTime() || startMs >= window.end.getTime()) continue;
      if (delta !== null) map.set(startMs, Math.max(0, delta));
    }
    return map;
  }

  _buildCostPoints(result, costId, revenueId, window) {
    const costMap = this._buildDeltaMap(result[costId] || [], window);
    const revenueMap = this._buildDeltaMap(result[revenueId] || [], window);
    const starts = [...new Set([...costMap.keys(), ...revenueMap.keys()])].sort((a, b) => a - b);
    return starts.map(startMs => {
      const cost = costMap.get(startMs) ?? 0;
      const revenue = revenueMap.get(startMs) ?? 0;
      return {
        startMs,
        label: this._formatCostBucketLabel(startMs, window.period, window.range),
        cost,
        revenue,
        net: revenue - cost,
      };
    });
  }

  _formatCostBucketLabel(startMs, period, range) {
    const d = new Date(startMs);
    if (period === 'hour') return String(d.getHours()).padStart(2, '0');
    if (period === 'month') return d.toLocaleDateString(undefined, { month: 'short' });
    if (range === 'month') return String(d.getDate());
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  _formatMoney(value, digits = 2) {
    const amount = Number(value) || 0;
    return `${amount.toFixed(digits)} EUR`;
  }

  _formatSignedMoney(value) {
    const amount = Number(value) || 0;
    const sign = amount > 0 ? '+' : '';
    return `${sign}${amount.toFixed(2)} EUR`;
  }

  _formatEnergy(value, digits = 2) {
    const amount = Number(value) || 0;
    return `${amount.toFixed(digits)} kWh`;
  }

  _formatSignedEnergy(value) {
    const amount = Number(value) || 0;
    const sign = amount > 0 ? '+' : '';
    return `${sign}${amount.toFixed(2)} kWh`;
  }

  _renderCostChart(points) {
    if (!points.length) return null;

    const isEnergy = this._costMode === 'energy';
    const unitLabel = isEnergy ? 'kWh' : 'EUR';
    const costLabel = isEnergy ? 'import' : 'cost';
    const revenueLabel = isEnergy ? 'export' : 'revenue';

    const chartW = 640;
    const chartH = 320;
    const padL = 54;
    const padR = 24;
    const padT = 36;
    const padB = 42;
    const plotW = chartW - padL - padR;
    const plotH = chartH - padT - padB;
    const maxValue = Math.max(0.01, ...points.flatMap(p => [p.cost, p.revenue]));
    const scaleMax = maxValue * 1.15;
    const groupW = plotW / points.length;
    const barGap = Math.min(4, Math.max(1.5, groupW * 0.08));
    const barW = Math.max(1.5, Math.min(18, (groupW - barGap * 3) / 2));
    const yPos = (value) => padT + plotH - (value / scaleMax) * plotH;

    const tickCount = 4;
    const yTicks = Array.from({ length: tickCount + 1 }, (_, i) => {
      const val = (scaleMax * i) / tickCount;
      return { val, y: yPos(val) };
    });

    const range = COST_RANGES[this._costRange] ? this._costRange : 'day';
    const labelEvery = range === 'day' ? 2 : Math.max(1, Math.ceil(points.length / 8));

    return svg`
      <svg class="cost-chart" viewBox="0 0 ${chartW} ${chartH}" preserveAspectRatio="xMidYMid meet">
        ${yTicks.map(t => svg`
          <line x1="${padL}" y1="${t.y}" x2="${chartW - padR}" y2="${t.y}"
            stroke="var(--vcc-border, #e0e0e0)" stroke-width="0.5"
            stroke-dasharray="${t.val === 0 ? 'none' : '4,3'}" />
          <text x="${padL - 7}" y="${t.y + 3.5}" text-anchor="end"
            class="cost-axis-label">${isEnergy ? this._formatEnergy(t.val, t.val >= 10 ? 0 : 1).replace(' kWh', '') : this._formatMoney(t.val, t.val >= 10 ? 0 : 1).replace(' EUR', '')}</text>
        `)}

        ${points.map((point, i) => {
          const xCenter = padL + i * groupW + groupW / 2;
          const costH = padT + plotH - yPos(point.cost);
          const revenueH = padT + plotH - yPos(point.revenue);
          return svg`
            <g class="cost-bar-group" @click=${(e) => this._onBarClick(e, 'history', i)}>
              <rect x="${xCenter - barW - barGap / 2}" y="${yPos(point.cost)}"
                width="${barW}" height="${Math.max(1, costH)}"
                fill="var(--vcc-error, #f44336)" opacity="0.72" rx="1.5" />
              <rect x="${xCenter + barGap / 2}" y="${yPos(point.revenue)}"
                width="${barW}" height="${Math.max(1, revenueH)}"
                fill="var(--vcc-success, #4caf50)" opacity="0.78" rx="1.5" />
            </g>
            ${((range === 'day' && new Date(point.startMs).getHours() % labelEvery === 0)
              || (range !== 'day' && (i % labelEvery === 0 || i === points.length - 1))) ? svg`
              <text x="${xCenter}" y="${chartH - 10}" text-anchor="middle"
                class="cost-axis-label">${point.label}</text>
            ` : nothing}
          `;
        })}

        <text x="${padL + 0}" y="${padT - 14}" text-anchor="end"
          class="cost-axis-unit">${unitLabel}</text>

        ${(() => {
          if (!this._tooltipBar || this._tooltipBar.chartId !== 'history') return nothing;
          const { index } = this._tooltipBar;
          if (index < 0 || index >= points.length) return nothing;
          const point = points[index];
          const xCenter = padL + index * groupW + groupW / 2;
          const barTopY = Math.min(yPos(point.cost), yPos(point.revenue));
          const tw = 120;
          const th = 52;
          let ty = barTopY - th - 8;
          if (ty < 2) ty = Math.max(yPos(point.cost), yPos(point.revenue)) + Math.max(padT + plotH - yPos(point.cost), padT + plotH - yPos(point.revenue)) + 8;
          let tx = xCenter - tw / 2;
          tx = Math.max(padL, Math.min(tx, chartW - padR - tw));
          const costVal = isEnergy ? this._formatEnergy(point.cost) : this._formatMoney(point.cost);
          const revVal = isEnergy ? this._formatEnergy(point.revenue) : this._formatMoney(point.revenue);
          const timeLabel = COST_RANGES[range]?.period === 'hour' ? `${point.label}:00` : point.label;
          return svg`
            <g class="cost-bar-tooltip">
              <rect x="${tx}" y="${ty}" width="${tw}" height="${th}" rx="5"
                fill="var(--vcc-card-bg, var(--card-background-color, #fff))"
                fill-opacity="0.95"
                stroke="var(--vcc-border, #e0e0e0)" stroke-width="0.8" />
              <text x="${tx + tw / 2}" y="${ty + 15}" text-anchor="middle"
                class="cost-tooltip-time">${timeLabel}</text>
              <text x="${tx + tw / 2}" y="${ty + 31}" text-anchor="middle"
                class="cost-tooltip-cost">${costLabel}: ${costVal}</text>
              <text x="${tx + tw / 2}" y="${ty + 47}" text-anchor="middle"
                class="cost-tooltip-revenue">${revenueLabel}: ${revVal}</text>
            </g>
          `;
        })()}
      </svg>
    `;
  }

  _renderCostSummary(points) {
    const totalCost = points.reduce((sum, p) => sum + p.cost, 0);
    const totalRevenue = points.reduce((sum, p) => sum + p.revenue, 0);
    const net = totalRevenue - totalCost;
    const isEnergy = this._costMode === 'energy';
    const costLabel = isEnergy ? 'Import' : 'Cost';
    const revenueLabel = isEnergy ? 'Export' : 'Revenue';
    const netLabel = 'Net';
    return html`
      <div class="cost-summary">
        <div class="cost-summary-item cost">
          <span>${costLabel}</span>
          <strong>${isEnergy ? this._formatEnergy(totalCost) : this._formatMoney(totalCost)}</strong>
        </div>
        <div class="cost-summary-item revenue">
          <span>${revenueLabel}</span>
          <strong>${isEnergy ? this._formatEnergy(totalRevenue) : this._formatMoney(totalRevenue)}</strong>
        </div>
        <div class="cost-summary-item ${net >= 0 ? 'positive' : 'negative'}">
          <span>${netLabel}</span>
          <strong>${isEnergy ? this._formatSignedEnergy(net) : this._formatSignedMoney(net)}</strong>
        </div>
      </div>
    `;
  }

  _renderHistoryView() {
    const isEnergy = this._costMode === 'energy';
    const modes = html`
      <div class="cost-mode-group">
        <button
          class="cost-mode-btn ${!isEnergy ? 'active' : ''}"
          @click=${() => this._setCostMode('cost')}
          title="Cost / Revenue in EUR"
        >
          <ha-icon icon="mdi:currency-eur"></ha-icon>
          <span>EUR</span>
        </button>
        <button
          class="cost-mode-btn ${isEnergy ? 'active' : ''}"
          @click=${() => this._setCostMode('energy')}
          title="Import / Export in kWh"
        >
          <ha-icon icon="mdi:transmission-tower"></ha-icon>
          <span>kWh</span>
        </button>
      </div>`;
    const costEntity1 = isEnergy ? this._state('sensor', 'grid_energy_import') : this._state('sensor', 'grid_energy_cost');
    const costEntity2 = isEnergy ? this._state('sensor', 'grid_energy_export') : this._state('sensor', 'grid_energy_revenue');
    if (!costEntity1 || !costEntity2) {
      this._costStatsState = { status: 'idle', key: null, points: [], error: null };
      const msg = isEnergy
        ? 'Grid energy import and export sensors are not available for this entity prefix.'
        : 'Grid energy cost and revenue sensors are not available for this entity prefix.';
      return html`
        ${modes}
        <div class="warning">
          <ha-icon icon="mdi:alert-outline"></ha-icon>
          <span>${msg}</span>
        </div>`;
    }

    const range = COST_RANGES[this._costRange] ? this._costRange : 'day';
    this._ensureCostStatsLoaded();

    const state = this._costStatsState;
    const points = state.points || [];
    const costOffset = this._costRangeOffsets?.[range] ?? 0;
    const periodLabel = this._formatCostPeriodLabel(range);

    const costLegendLabel = isEnergy ? 'Import' : 'Cost';
    const revenueLegendLabel = isEnergy ? 'Export' : 'Revenue';

    return html`
      <div class="history-container">
        <div class="history-toolbar">
          ${modes}
          <div class="cost-range-group">
            ${Object.entries(COST_RANGES).map(([key, meta]) => html`
              <button
                class="cost-range-btn ${range === key ? 'active' : ''}"
                @click=${() => this._setCostRange(key)}
                title=${meta.label}
              >
                <ha-icon .icon=${meta.icon}></ha-icon>
                <span>${meta.label}</span>
              </button>
            `)}
          </div>
          <div class="cost-period-nav">
            <button
              class="cost-period-btn"
              @click=${() => this._shiftCostPeriod(-1)}
              title="Previous ${COST_RANGES[range].label.toLowerCase()}"
            >
              <ha-icon icon="mdi:chevron-left"></ha-icon>
            </button>
            <div class="cost-period-label">${periodLabel}</div>
            <button
              class="cost-period-btn"
              ?disabled=${costOffset === 0}
              @click=${() => this._shiftCostPeriod(1)}
              title="Next ${COST_RANGES[range].label.toLowerCase()}"
            >
              <ha-icon icon="mdi:chevron-right"></ha-icon>
            </button>
            <button class="cost-refresh-btn"
              @click=${() => this._refreshCostStats()}
              title="Refresh statistics">
              <ha-icon icon="mdi:refresh"></ha-icon>
            </button>
          </div>
        </div>

        ${state.status === 'loading' ? html`
          <div class="cost-loading">
            <ha-icon icon="mdi:chart-bar"></ha-icon>
            <span>Loading statistics...</span>
          </div>
        ` : nothing}

        ${state.status === 'error' ? html`
          <div class="warning">
            <ha-icon icon="mdi:alert-outline"></ha-icon>
            <span>${state.error || 'Unable to load cost statistics.'}</span>
          </div>
        ` : nothing}

        ${state.status === 'empty' ? html`
          <div class="warning">
            <ha-icon icon="mdi:alert-outline"></ha-icon>
            <span>No ${isEnergy ? 'energy' : 'cost'} statistics are available for this range. Check that recorder includes these sensors and has enough statistics data.</span>
          </div>
        ` : nothing}

        ${state.status === 'ready' ? html`
          ${this._renderCostSummary(points)}
          ${this._renderCostChart(points)}
          <div class="plan-legend">
            <div class="plan-legend-item">
              <span class="plan-legend-dot" style="background: var(--vcc-error)"></span>
              <span>${costLegendLabel}</span>
            </div>
            <div class="plan-legend-item">
              <span class="plan-legend-dot" style="background: var(--vcc-success)"></span>
              <span>${revenueLegendLabel}</span>
            </div>
          </div>
        ` : nothing}
      </div>`;
  }

  // ── Plan view ────────────────────────────────────────────

  _renderPlanView() {
    return html`
      <div class="plan-container">
        ${this._renderPlanTabs()}
        ${this._planPage === 'auto'
          ? this._renderAutoPlanPage()
          : this._renderFixedPlanPage(this._fixedPlanNumber)}
      </div>`;
  }

  _fixedPlansWarning() {
    if (this._state('sensor', 'fixed_plans')) return null;
    if (!this._warnedMissingFixedPlans) {
      this._warnedMissingFixedPlans = true;
      console.warn(
        `[victron-charge-controller-card] no entity matching ${this._eid('sensor', 'fixed_plans')} found — `
        + 'the integration may be older than the card, or the entity is missing. '
        + 'Update/restart Home Assistant so card and integration match.',
      );
    }
    return `Check *${this.config.entity_prefix}_fixed_plans. Update or restart Home Assistant so the integration matches the card.`;
  }

  _openPlanPage(page) {
    this._closePicker();
    this._chartPeriods = {};
    this._planPage = page;
    this._planNameEditing = false;
    this._planNameDraft = '';
    if (typeof page === 'number') this._fixedPlanNumber = page;
    this._syncPolling();
    this.requestUpdate();
  }

  _openNewFixedPlan(plans) {
    const next = this._nextFixedPlanNumber(plans);
    if (next == null) return;
    this._openPlanPage(next);
  }

  _renderPlanTabs() {
    const { plans, active } = this._getFixedPlans();
    const numbers = Object.keys(plans).map(Number).sort((a, b) => a - b);
    const page = this._planPage;
    return html`
      <div class="plan-page-tabs">
        <button
          class="plan-page-btn ${page === 'auto' ? 'active' : ''}"
          @click=${() => this._openPlanPage('auto')}
          title="Auto-planned hours"
        >
          <ha-icon icon="mdi:auto-fix"></ha-icon>
          <span>Auto</span>
        </button>
        ${numbers.map(n => html`
          <div
            class="plan-page-btn ${page === n ? 'active' : ''}"
            role="button"
            tabindex="0"
            @click=${() => this._openPlanPage(n)}
            @keydown=${(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); this._openPlanPage(n); } }}
            title=${plans[n].name ? `Fixed plan ${n}: "${plans[n].name}"` : `Fixed plan ${n}`}
          >
            <span class="plan-tab-select">${plans[n].name || n}</span>
            <span
              class="plan-tab-check ${active === n ? 'checked' : ''}"
              title=${active === n ? 'Plan is active' : 'Plan is inactive'}
            >
              <ha-icon .icon=${active === n ? 'mdi:check-circle' : 'mdi:check-circle-outline'}></ha-icon>
            </span>
          </div>
        `)}
        <button
          class="plan-page-btn plan-tab-add"
          @click=${() => this._openNewFixedPlan(plans)}
          title="New fixed plan"
        >+</button>
      </div>`;
  }

  _renderFixedPlanPage(planNumber) {
    const { plans, active } = this._getFixedPlans();
    const planData = plans[planNumber] || {
      charge_hours: [], discharge_hours: [], pv_charge_hours: [], name: '',
    };
    const isActive = active === planNumber;
    const editing = this._planNameEditing;
    const titleRow = editing ? html`
      <div class="fixed-plan-title-row">
        <input
          class="plan-name-input"
          type="text"
          maxlength="10"
          .value=${this._planNameDraft}
          placeholder="Plan name"
          @input=${(e) => { this._planNameDraft = e.target.value; }}
          @keydown=${(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              this._confirmFixedPlanRename(planNumber);
            } else if (e.key === 'Escape') {
              e.preventDefault();
              this._cancelFixedPlanRename();
            }
          }}
        >
        <button
          class="plan-name-confirm"
          @click=${() => this._confirmFixedPlanRename(planNumber)}
          title="Save name"
        >
          <ha-icon icon="mdi:check"></ha-icon>
        </button>
        <button
          class="plan-name-cancel"
          @click=${() => this._cancelFixedPlanRename()}
          title="Cancel"
        >
          <ha-icon icon="mdi:close"></ha-icon>
        </button>
      </div>
    ` : html`
      <div class="fixed-plan-title-row">
        <span class="fixed-plan-title">${this._fixedPlanDisplayName(planNumber, planData)}</span>
        <button
          class="plan-name-pen"
          @click=${() => this._beginFixedPlanRename(planNumber)}
          title="Rename plan"
        >
          <ha-icon icon="mdi:pencil-outline"></ha-icon>
        </button>
      </div>
    `;
    return html`
      <div class="fixed-plan-editor">
        <div class="fixed-plan-header">
          ${titleRow}
          <div class="fixed-plan-actions">
            <button
              class="fixed-plan-activate ${isActive ? 'checked' : ''}"
              @click=${() => this._activateFixedPlan(planNumber, isActive)}
              title=${isActive ? 'Deactivate plan' : 'Activate plan'}
            >
              <ha-icon .icon=${isActive ? 'mdi:check-circle' : 'mdi:check-circle-outline'}></ha-icon>
              <span>${isActive ? 'Active' : 'Inactive'}</span>
            </button>
            <button
              class="fixed-plan-remove"
              @click=${() => this._removeFixedPlan(planNumber)}
              title="Delete plan"
            >
              <ha-icon icon="mdi:trash-can-outline"></ha-icon>
            </button>
          </div>
        </div>
        <div class="fixed-plan-hint">
          ${isActive ? FIXED_PLAN_HELP : 'Activate to replace matching hours in today’s and tomorrow’s schedule.'}
        </div>
        <div class="blocked-group">
          <span class="blocked-label">Charging</span>
          ${this._renderHourChips({
            selected: planData.charge_hours,
            activeClass: 'charge',
            onClick: h => this._toggleFixedPlanHour(planNumber, h, 'charge', planData.charge_hours),
          })}
        </div>
        <div class="blocked-group">
          <span class="blocked-label">PV Charging</span>
          ${this._renderHourChips({
            selected: planData.pv_charge_hours,
            activeClass: 'pv',
            onClick: h => this._toggleFixedPlanHour(planNumber, h, 'pv_charge', planData.pv_charge_hours),
          })}
        </div>
        <div class="blocked-group">
          <span class="blocked-label">Discharging</span>
          ${this._renderHourChips({
            selected: planData.discharge_hours,
            activeClass: 'discharge',
            onClick: h => this._toggleFixedPlanHour(planNumber, h, 'discharge', planData.discharge_hours),
          })}
        </div>
      </div>`;
  }

  _setPlanChartMode(mode) {
    if (mode === 'pv' && !this._solarForecast.usable) return;
    if (mode === this._planChartMode) return;
    this._finishThresholdDrag(false);
    this._onBarPointerUp();
    this._barLongPressFired = false;
    this._closePicker();
    clearTimeout(this._tooltipHideTimer);
    this._tooltipHideTimer = null;
    this._tooltipBar = null;
    this._planChartMode = mode;
    this._chartPeriods = {};
    this.requestUpdate();
  }

  _renderAutoPlanPage() {
    this._chartPeriods = {};
    const forecast = this._solarForecast;
    return html`
      ${this._renderPlanControls()}
      <div class="forecast-mode-row">
        <ha-icon icon="mdi:currency-eur" title="Price" role="img" aria-label="Price"></ha-icon>
        <ha-switch aria-label="PV forecast view" aria-describedby="forecast-status"
          .checked=${this._planChartMode === 'pv'} .disabled=${!forecast.usable}
          @change=${e => this._setPlanChartMode(e.target.checked ? 'pv' : 'price')}></ha-switch>
        <ha-icon icon="mdi:solar-power" title="PV forecast" role="img" aria-label="PV forecast"></ha-icon>
        <span id="forecast-status" class="forecast-status" role="status">${forecast.usable ? '' : String(forecast.reason).replaceAll('_', ' ')}</span>
      </div>
      ${this._planChartMode === 'pv' && forecast.usable ? this._renderSolarForecast() : this._renderAutoPlanContent()}
    `;
  }

  _renderSolarForecast() {
    const forecast = this._solarForecast;
    const plan = this._state('sensor', 'charge_plan')?.attributes?.plan;
    const charts = buildForecastCharts(forecast, this._enrichPlanDisplayState(Array.isArray(plan) ? plan : []));
    return html`
      <div class="plan-chart-container">
        ${charts.days.map((day, index) => html`
          <div class="plan-chart-label">
            <span>${index === 0 ? 'Today' : 'Tomorrow'} <span class="plan-chart-date">${day.date}</span></span>
            <span class="plan-pv-totals">PV 10%: ${day.pv10Kwh === null ? 'unavailable' : this._formatEnergy(day.pv10Kwh, 1)} - PV: ${day.pvKwh === null ? 'unavailable' : this._formatEnergy(day.pvKwh, 1)}</span>
            ${index === 0 ? this._renderPlanLegendButton() : nothing}
          </div>
          ${day.hours.every(hour => hour.price === null) ? html`<div class="forecast-status">Prices not yet available</div>` : nothing}
          ${this._renderSolarChart(day, charts, forecast.time_zone)}
        `)}
        ${this._renderPlanLegendDialog(html`
          <span class="plan-legend-item"><span class="plan-legend-dot" style="background:#fff59d"></span>PV estimate</span>
          <span class="plan-legend-item"><span class="plan-legend-dot" style="background:#fbc02d"></span>PV lower estimate (10%)</span>
        `)}
        <div class="forecast-status">${forecast.time_zone}${Number.isFinite(Date.parse(forecast.source_updated_at)) ? ` · Forecast updated: ${forecastTime(Date.parse(forecast.source_updated_at), forecast.time_zone)}` : ''}</div>
      </div>`;
  }

  _renderSolarChart(day, scales, timeZone) {
    const chartW = 600;
    const left = 50, right = chartW - 50, top = 38, bottom = 240;
    const now = Date.now();
    const chartId = `solar-${day.date}`;
    this._chartPeriods[chartId] = day.hours;
    const groups = this._planHourGroups(day.hours);
    const x = time => left + (time - day.start) / (day.end - day.start) * (right - left);
    const priceY = price => bottom - (price - scales.priceMin) / (scales.priceMax - scales.priceMin) * (bottom - top);
    const baseline = priceY(0);
    const pvY = power => priceY(power / scales.pvMax * scales.priceMax);
    const details = group => day.slots.filter(slot => slot.start < group.end && slot.end > group.start).map(slot =>
      `${forecastTime(slot.start, timeZone)}–${forecastTime(slot.end, timeZone)} · Price: ${slot.price === null ? 'unavailable' : `${slot.price.toFixed(2)} ct/kWh`} · PV: ${slot.pv_estimate === null ? 'unavailable' : `${slot.pv_estimate.toFixed(2)} kW`} · Lower: ${slot.pv_estimate10 === null ? 'unavailable' : `${slot.pv_estimate10.toFixed(2)} kW`}`);
    return html`
      <svg class="plan-chart solar-chart" viewBox=${`0 0 ${chartW} 280`} role="group" aria-label=${`PV forecast and prices for ${day.date}, ${timeZone}`}>
        ${[0, 1, 2, 3, 4].map(index => {
          const y = bottom - index / 4 * (bottom - top);
          const price = scales.priceMin + index / 4 * (scales.priceMax - scales.priceMin);
          return svg`
            <line x1=${left} x2=${right} y1=${y} y2=${y} stroke="var(--vcc-border, #ddd)" stroke-width="0.5" />
            <text x=${left - 6} y=${y + 4} text-anchor="end" class="plan-axis-label">${price.toFixed(1)}</text>
            <text x=${right + 6} y=${y + 4} class="plan-axis-label">${(price / scales.priceMax * scales.pvMax).toFixed(1)}</text>`;
        })}
        <line x1=${left} x2=${right} y1=${baseline} y2=${baseline} stroke="var(--vcc-text-secondary, #888)" stroke-width="1" />
        <text x=${left} y="22" class="plan-axis-unit">ct/kWh</text>
        <text x=${right} y="22" text-anchor="end" class="plan-axis-unit">kW</text>
        ${this._renderPlanPatterns()}
        ${day.hours.map(hour => this._renderPlanBar(hour, {
          ...this._planBarGeometry(hour, x(hour.start), x(hour.end) - x(hour.start)),
          colX: x(hour.start), colW: x(hour.end) - x(hour.start), padT: top, plotH: bottom - top,
          barY: Math.min(baseline, priceY(hour.price)), barH: hour.price === null ? 0 : Math.abs(priceY(hour.price) - baseline) || 1,
          isPast: hour.end <= now, isCurrent: hour.start <= now && now < hour.end,
        }))}
        ${forecastAreas(day.intervals, 'pv_estimate', x, pvY, baseline).map(path => svg`<path d=${path} fill="#fff59d" fill-opacity="0.3" stroke="#f9d95b" stroke-width="1.5" />`)}
        ${forecastAreas(day.intervals, 'pv_estimate10', x, pvY, baseline).map(path => svg`<path d=${path} fill="#fbc02d" fill-opacity="0.35" stroke="#e0a800" stroke-width="1.5" />`)}
        ${groups.filter(group => group.hour % 2 === 0 || (group.start <= now && now < group.end)).map(group => svg`
          <text x=${(x(group.start) + x(group.end)) / 2} y="260" text-anchor="middle"
            class="plan-axis-label ${group.start <= now && now < group.end ? 'plan-current-hour' : ''}">${String(group.hour).padStart(2, '0')}</text>`)}
        ${groups.map(group => this._renderHourTarget(group, chartId,
          { x: x(group.start), width: x(group.end) - x(group.start), top, height: bottom - top },
          details(group)))}
        ${this._renderHourTooltip(chartId, groups, details)}
      </svg>
    `;
  }

  _priceChartData() {
    const { plan, price_formula_configured } = this._state('sensor', 'charge_plan')?.attributes ?? {};
    if (!Array.isArray(plan) || plan.length === 0) return null;
    const [todayDate, tomorrowDate] = [...new Set(plan.map(p => p.date))].sort();
    const today = plan.filter(p => p.date === todayDate);
    const tomorrow = tomorrowDate ? plan.filter(p => p.date === tomorrowDate) : [];

    const directional = price_formula_configured === true;

    const plots = directional ? [
      { direction: 'charge', label: 'Import · Charging', unavailable: 'Import prices unavailable', priceKey: 'import_price' },
      { direction: 'discharge', label: 'Export · Discharging', unavailable: 'Export prices unavailable', priceKey: 'export_price' },
    ] : [{ priceKey: 'price' }];
    const periods = [...today, ...tomorrow];
    return { todayDate, tomorrowDate, today, tomorrow, directional, plots: plots.map(plot => {
      const prices = periods.map(entry => entry[plot.priceKey]).filter(Number.isFinite);
      return { ...plot, scale: this._priceChartScale(prices) };
    }) };
  }

  _priceChartScale(prices) {
    if (!prices.length) return null;
    const min = Math.min(...prices);
    const max = Math.max(...prices);
    const range = max - min || 1;
    const scaleMin = Math.min(-1, min);
    const scaleMax = Math.max(1, Math.ceil(max + range * 0.1));
    return { scaleMin, scaleMax };
  }

  _renderPriceDay(plan, chartId, { plots, directional }, thresholds) {
    const available = plots.map(plot => plan.some(entry => Number.isFinite(entry[plot.priceKey])));
    if (!available.some(Boolean)) return null;
    if (!directional) return this._renderPriceChart(plan, { ...plots[0], ...thresholds, chartId });
    return html`<div class="plan-price-plots">
      ${plots.map((plot, index) => html`<div role="group" aria-label=${plot.label}>
        <div class="plan-price-plot-title">${plot.label}</div>
        ${available[index] ? nothing : html`<div class="forecast-status">${plot.unavailable}</div>`}
        ${this._renderPriceChart(plan, { ...plot, ...thresholds, chartId: `${chartId}-${plot.direction}` })}
      </div>`)}
    </div>`;
  }

  _renderAutoPlanContent() {
    const thresholdContext = this._syncThresholdContext();
    const cutoffs = this._priceCutoffs(thresholdContext, true);
    const chart = this._priceChartData();

    if (!chart) {
      return html`
        <div class="warning">
          <ha-icon icon="mdi:alert-outline"></ha-icon>
          <span>No charge plan data available.</span>
        </div>`;
    }

    const { todayDate, tomorrowDate, today, tomorrow } = chart;
    const currentPrice = this._currentPricesLabel();
    const todayPlan = this._enrichPlanDisplayState(today);
    const tomorrowPlan = this._enrichPlanDisplayState(tomorrow);

    const { chargeThreshold: ctCharge, dischargeThreshold: ctDischarge } = cutoffs;
    const thresholds = { ...cutoffs, thresholdContext };
    const todayChart = this._renderPriceDay(todayPlan, 'today', chart, thresholds);
    const tomorrowChart = this._renderPriceDay(tomorrowPlan, 'tomorrow', chart, thresholds);

    if (!todayChart && !tomorrowChart) {
      return html`
        <div class="warning">
          <ha-icon icon="mdi:alert-outline"></ha-icon>
          <span>No EPEX price data available.</span>
        </div>`;
    }

    return html`
      <div class="plan-chart-container">
        <div class="plan-toolbar">
          <div class="plan-toolbar-left">
            <div class="plan-current-price">
              <ha-icon icon="mdi:currency-eur"></ha-icon>
              <span><strong>${currentPrice}</strong></span>
            </div>
          </div>
          <div class="plan-toolbar-right">
            ${(() => {
              const lastUpdate = this._state('sensor', 'last_schedule_update');
              if (!lastUpdate || lastUpdate.state === 'unknown' || lastUpdate.state === 'unavailable') return nothing;
              const dt = new Date(lastUpdate.state);
              if (isNaN(dt.getTime())) return nothing;
              const diffMs = Date.now() - dt.getTime();
              const diffMin = Math.floor(diffMs / 60000);
              let ago;
              if (diffMin < 1) ago = 'just now';
              else if (diffMin < 60) ago = `${diffMin} min ago`;
              else { const h = Math.floor(diffMin / 60); ago = `${h}h ${diffMin % 60}m ago`; }
              return html`<span class="plan-last-update">Updated: ${ago}</span>`;
            })()}
            <button class="action-btn plan-recalc-btn"
              @click=${() => this._pressButton('recalculate_schedule')}>
              <ha-icon icon="mdi:refresh"></ha-icon>
              Recalculate
            </button>
          </div>
        </div>

        <div class="plan-chart-label">
          ${todayChart ? html`<span>Today <span class="plan-chart-date">${todayDate}</span></span>`
            : html`<span class="plan-chart-label-muted">Today — prices unavailable</span>`}
          ${this._renderPlanLegendButton()}
        </div>
        ${todayChart}

        ${tomorrowChart ? html`
          <div class="plan-chart-label"><span>Tomorrow <span class="plan-chart-date">${tomorrowDate}</span></span></div>
          ${tomorrowChart}
        ` : html`
          <div class="plan-chart-label plan-chart-label-muted">Tomorrow — prices not yet available</div>
        `}

        ${this._renderPlanLegendDialog(html`
          ${ctCharge !== null ? html`
            <div class="plan-legend-item">
              <span class="plan-legend-line" style="border-color: var(--vcc-success)"></span>
              <span>${thresholdContext.relative ? 'Charge Cutoff' : 'Charge Threshold'}</span>
            </div>
          ` : nothing}
          ${ctDischarge !== null ? html`
            <div class="plan-legend-item">
              <span class="plan-legend-line" style="border-color: var(--vcc-warning)"></span>
              <span>${thresholdContext.relative ? 'Discharge Cutoff' : 'Discharge Threshold'}</span>
            </div>
          ` : nothing}
        `)}
      </div>`;
  }

  // ── Shared header and messages ────────────────────────────

  _currentServiceError() {
    if (!this._lastServiceError) return null;
    const remaining = this._lastServiceError.ts + 6000 - Date.now();
    if (remaining <= 0) {
      // Keep a failure readable until the operator closes the dialog.
      if (!this.renderRoot?.querySelector?.('.message-dialog')?.open) this._lastServiceError = null;
    } else if (this.isConnected && !this._serviceErrorTimer) {
      this._serviceErrorTimer = setTimeout(() => {
        this._serviceErrorTimer = null;
        this.requestUpdate();
      }, remaining);
    }
    return this._lastServiceError?.message;
  }

  _headerState(modeEntity, view) {
    const messages = this._gxMessages();
    const { errors, warnings } = messages;
    const serviceError = this._currentServiceError();
    if (serviceError) errors.push(['Service call failed', serviceError]);
    if (!modeEntity && view !== 'diagnostics') {
      errors.push(['Victron Charge Control entities not found', `Check entity prefix: ${this.config.entity_prefix}`]);
      return { messages };
    }
    const fixedPlansWarning = view === 'plan' && this._fixedPlansWarning();
    if (fixedPlansWarning) warnings.push(['Fixed-plan data not found', fixedPlansWarning]);

    const actionSensor = this._state('sensor', 'desired_action');
    const action = Object.hasOwn(ACTION_META, actionSensor?.state) ? actionSensor.state : 'unavailable';
    const recovery = ['auto', 'manual'].includes(modeEntity?.state) ? actionSensor?.attributes : undefined;
    const recoveryTarget = recovery?.soc_recovery_target;
    const recoveryPauseReason = RECOVERY_PAUSE_REASONS.get(recovery?.soc_recovery_pause_reason);
    let chargingTarget;
    if (recoveryPauseReason) {
      const target = Number.isFinite(recoveryTarget) ? ` to ${recoveryTarget}%` : '';
      warnings.push([`SOC recovery${target} paused`, recoveryPauseReason]);
    } else if (Number.isFinite(recoveryTarget)) {
      if (action === 'charge') {
        chargingTarget = `${recoveryTarget}%`;
      } else if (action === 'idle') {
        warnings.push([`SOC recovery to ${recoveryTarget}%`,
          recovery.soc_recovery_paused_by_max_soc ? 'Paused by Max SOC' : 'Awaiting restart']);
      }
    }
    const feedIn = this._val('sensor', 'grid_feed_in_status');
    const feedInStatus = Object.hasOwn(FEED_IN_META, feedIn) ? feedIn : 'unavailable';
    const showFeedIn = ['default', 'reduced'].includes(feedInStatus);
    const showAction = !['unavailable', 'blocked'].includes(action);
    if (!showFeedIn) warnings.push(['Grid feed-in', FEED_IN_META[feedInStatus].label]);
    if (!showAction) warnings.push(['Desired action', ACTION_META[action].label]);
    return {
      messages, chargingTarget,
      action: showAction ? action : null,
      feedInStatus: showFeedIn ? feedInStatus : null,
    };
  }

  _renderHeaderStatus(view, viewTitle, { action, chargingTarget, feedInStatus, messages }) {
    const viewIcon = {
      settings: 'mdi:battery-charging-wireless', overview: 'mdi:view-dashboard',
      plan: 'mdi:calendar', history: 'mdi:chart-bar', diagnostics: 'mdi:stethoscope',
    }[view];
    const open = this._folds.header ?? false;
    const actionLabel = chargingTarget ? `Recovery ${chargingTarget}` : ACTION_META[action]?.label ?? '—';
    const actionTitle = chargingTarget ? `SOC recovery charging to ${chargingTarget}` : 'Desired action';
    return html`
      <button class="header-title" type="button" aria-expanded=${open} aria-controls="status-details"
        aria-label=${`${viewTitle} · Controller status`} title="Controller status"
        @click=${() => {
          this._folds.header = !this._folds.header;
          this.requestUpdate();
        }}>
        <ha-icon .icon=${viewIcon} aria-hidden="true"></ha-icon>
        <span>${viewTitle}</span>
        <ha-icon icon="mdi:chevron-down" aria-hidden="true"></ha-icon>
      </button>
      <div class="header-summary" role="status">
        ${messages.off ? html`<strong title="Control off">Off</strong>` : nothing}
        ${!open && !messages.off && action && action !== 'idle' ? html`
          <strong data-action=${action} title=${actionTitle}>
            <ha-icon .icon=${ACTION_META[action].icon} aria-hidden="true"></ha-icon>
            <span>${actionLabel}</span>
          </strong>` : nothing}
        ${!open && feedInStatus === 'reduced' ? html`
          <strong data-feed-in="reduced" title="Reduced feed-in limit">
            <ha-icon icon="mdi:transmission-tower" aria-hidden="true"></ha-icon>
            <span>Reduced <span class="feed-word">feed-in </span>limit</span>
          </strong>` : nothing}
      </div>
      <dl id="status-details" ?hidden=${!open} aria-live="polite">
        <div>
          <dt>Desired action</dt>
          <dd data-action=${action ?? nothing} title=${chargingTarget ? actionTitle : nothing}>${actionLabel}</dd>
        </div>
        <div>
          <dt>Feed-in limit</dt>
          <dd data-feed-in=${feedInStatus ?? nothing}>${FEED_IN_META[feedInStatus]?.label ?? '—'}</dd>
        </div>
      </dl>`;
  }

  _messageIcon(type) {
    return html`<ha-icon class=${type + '-icon'} icon=${type === 'error' ? 'mdi:exclamation-thick' : 'mdi:alert'}
      aria-hidden="true"></ha-icon>`;
  }

  _renderMessageButton({ errors, warnings }) {
    if (!errors.length && !warnings.length) return nothing;
    const summary = [
      errors.length && `${errors.length} error${errors.length === 1 ? '' : 's'}`,
      warnings.length && `${warnings.length} warning${warnings.length === 1 ? '' : 's'}`,
    ].filter(Boolean).join(', ');
    return html`
      <button class="message-button" type="button" aria-haspopup="dialog"
        aria-label=${`Show messages, ${summary}`} title=${summary}
        @click=${() => this.renderRoot.querySelector('.message-dialog').showModal()}>
        ${errors.length ? this._messageIcon('error') : nothing}
        ${warnings.length ? this._messageIcon('warning') : nothing}
      </button>`;
  }

  _renderMessageDialog({ errors, warnings, repair, blocked }) {
    const group = (heading, icon, items) => items.length ? html`
      <section class="message-group">
        <h3>${icon}${heading} <span>${items.length}</span></h3>
        <ul>
          ${items.map(([title, detail]) => html`<li><strong>${title}</strong><span>${detail}</span></li>`)}
        </ul>
      </section>` : nothing;
    return html`
      <dialog class="message-dialog" aria-labelledby="message-title"
        @click=${e => { if (e.target === e.currentTarget) e.currentTarget.close(); }}
        @close=${() => {
          if (!this.isConnected) return;
          this.requestUpdate();
          this.updateComplete.then(() => this.renderRoot.querySelector('.message-button, .help-btn')?.focus());
        }}>
        <div class="vcc-help-dialog">
          <div class="vcc-help-header">
            <div>
              <h2 id="message-title">Controller messages</h2>
              ${blocked ? html`<span class="control-blocked">Control blocked</span>` : nothing}
            </div>
            <button type="button" class="vcc-help-close" aria-label="Close messages" autofocus
              @click=${e => e.currentTarget.closest('dialog').close()}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="message-body" aria-live="polite">
            ${group('Errors', this._messageIcon('error'), errors)}
            ${group('Warnings', this._messageIcon('warning'), warnings)}
            ${repair ? html`<a href="/config/repairs">${repair}</a>` : nothing}
            ${!errors.length && !warnings.length ? html`<p>No current messages</p>` : nothing}
          </div>
        </div>
      </dialog>`;
  }

  // ── Main render ─────────────────────────────────────────

  render() {
    this._chartPeriods = {};
    if (!this.hass || !this.config) return nothing;
    this._syncThresholdContext();
    this._clearStalePendings();

    const modeEntity = this._state('select', 'control_mode');
    const view = normalizeView(this.config.view);
    const header = this._headerState(modeEntity, view);
    const viewTitle = view[0].toUpperCase() + view.slice(1);

    return html`
      <ha-card>
        <div class="vcc-header" data-view=${view}>
          ${this._renderHeaderStatus(view, viewTitle, header)}
          <div class="header-help">
            <span class="message-status" role="status">${this._renderMessageButton(header.messages)}</span>
            ${this._renderGxConnection()}
            <button
              class="help-btn"
              type="button"
              aria-label="Show help"
              title="Show help"
              aria-haspopup="dialog"
              @click=${(e) => this._openHelp(null, e.currentTarget)}
            >
              <ha-icon icon="mdi:help-circle-outline"></ha-icon>
            </button>
          </div>
        </div>
        ${this._renderMessageDialog(header.messages)}
        <div class="card-content">
          ${!modeEntity && view !== 'diagnostics' ? html`<div class="warning">Entities not found</div>`
            : view === 'diagnostics' ? this._renderDiagnosticsView()
            : view === 'overview' ? this._renderOverviewView() : view === 'plan'
            ? this._renderPlanView()
            : (view === 'history' ? this._renderHistoryView() : this._renderControlsView())}
        </div>
      </ha-card>
      ${this._renderHelpDialog(view, viewTitle)}
      ${this._renderPlanPicker()}
    `;
  }

  _diagnosticsAdmin() {
    const user = this.hass?.user;
    return user?.is_admin && user.is_active !== false;
  }

  _renderDiagnosticsView() {
    if (!this._diagnosticsAdmin()) return html`<p>Diagnostics requires administrator access.</p>`;
    if (!this._diagnostics || this.hass.connected === false || this._diagnostics.poller.connection !== this.hass.connection) {
      return html`<p>Waiting for Home Assistant…</p>`;
    }
    return this._diagnostics.render();
  }

  _renderHelpDialog(view, viewTitle) {
    if (!this._helpOpen) return nothing;
    const topic = this._helpTopic;
    const content = topic ? (this._relativeAutoMode() && RELATIVE_SETTINGS_HELP[topic.key]) || SETTINGS_HELP[topic.key] : null;
    const sections = content
      ? (typeof content[0] === 'string' ? [{ heading: 'How it works', items: content }] : content)
      : HELP_TEXT[view];
    const title = topic ? (['charge_price_threshold', 'discharge_price_threshold'].includes(topic.key)
      ? this._priceThresholdLabel(topic.key.split('_')[0]) : topic.label) : `Help – ${viewTitle}`;
    const limits = topic?.unit != null ? this._sliderLimits(topic.key) : null;
    return html`
      <div
        class="vcc-help-overlay"
        role="presentation"
        @click=${(e) => { if (e.target === e.currentTarget) this._closeHelp(); }}
      >
        <div class="vcc-help-dialog" role="dialog" aria-modal="true" aria-label=${title}>
          <div class="vcc-help-header">
            <span class="vcc-help-title">${title}</span>
            <button
              class="vcc-help-close"
              type="button"
              aria-label="Close help"
              @click=${() => this._closeHelp()}
            >
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="vcc-help-body">
            ${topic?.key === 'target_setpoint' ? this._renderSetpoint({ details: true }) : nothing}
            ${topic?.source ? html`<section class="vcc-help-section">
              <h4 class="vcc-help-heading">Power sensor</h4>
              <code>${topic.source}</code>
            </section>` : nothing}
            ${limits ? html`
              <section class="vcc-help-section">
                <h4 class="vcc-help-heading">Allowed range</h4>
                <dl class="vcc-help-limits">
                  ${[['Minimum', limits.min], ['Maximum', limits.max], ['Step', limits.step]].map(([label, value]) => html`
                    <div><dt>${label}</dt><dd>${value}${topic.unit.trim() ? ` ${topic.unit.trim()}` : ''}</dd></div>
                  `)}
                </dl>
              </section>
            ` : nothing}
            ${sections.map(section => html`
              <section class="vcc-help-section">
                <h4 class="vcc-help-heading">${section.heading}</h4>
                <ul class="vcc-help-list">
                  ${section.items.map(item => {
                    if (Array.isArray(item)) {
                      return html`<li>${item.map(t => t.bold ? html`<strong>${t.text}</strong>` : t.text)}</li>`;
                    }
                    return html`<li>${item}</li>`;
                  })}
                </ul>
              </section>
            `)}
          </div>
        </div>
      </div>
    `;
  }

  // ── Styles ──────────────────────────────────────────────

  static get styles() {
    return css`
      /* ── Custom properties ─────────────────────── */
      :host {
        --vcc-accent:   var(--primary-color, #03a9f4);
        --vcc-bg:       var(--card-background-color, #fff);
        --vcc-border:   var(--divider-color, #e0e0e0);
        --vcc-text:     var(--primary-text-color, #212121);
        --vcc-text2:    var(--secondary-text-color, #757575);
        --vcc-success:  var(--success-color, #4caf50);
        --vcc-warning:  #ff6600;
        --vcc-error:    var(--error-color, #f44336);
        --vcc-info:     var(--info-color, #2196f3);
        --vcc-disabled: var(--disabled-color, #bdbdbd);
        --vcc-blocked-charging:    var(--success-color, #2e7d32);
        --vcc-blocked-discharging: var(--vcc-warning);
        --vcc-blocked-both:        var(--error-color, #f44336);
        --vcc-pv-charge:           #ffb74d;
      }
      ha-card { overflow: hidden; }

      /* ── Header ────────────────────────────────── */
      .vcc-header {
        display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px;
        container: vcc-header / inline-size; padding: 12px 16px 0; color: var(--vcc-text);
      }
      .vcc-header ha-icon { display: flex; flex: none; }
      .header-title {
        display: flex; align-items: center; gap: 6px; min-height: 36px;
        padding: 0; border: 0; border-radius: 6px; background: none;
        color: inherit; font: inherit; font-weight: 500; cursor: pointer;
      }
      .header-title:hover { color: var(--vcc-accent); }
      .header-title ha-icon:first-child { color: var(--vcc-accent); --mdc-icon-size: 22px; margin-right: 2px; }
      .header-title ha-icon:last-child { color: var(--vcc-text2); --mdc-icon-size: 18px; }
      .header-title[aria-expanded="true"] ha-icon:last-child { transform: rotate(180deg); }

      /* Fit one or two active labels in the height of the title button. */
      .header-summary {
        container: vcc-summary / inline-size; flex: 1; min-width: 0;
        display: flex; align-items: center; justify-content: center; flex-wrap: wrap;
        gap: 0 12px; font-size: 13px; line-height: 18px;
      }
      .header-summary strong {
        display: flex; align-items: center; justify-content: center; gap: 5px;
        max-width: 100%; font-weight: 500; overflow-wrap: anywhere;
      }
      .header-summary ha-icon { --mdc-icon-size: 16px; }
      .vcc-header [data-action="charge"] { color: color-mix(in srgb, var(--vcc-success) 68%, var(--vcc-text)); }
      .vcc-header [data-action="pv_charge"] { color: color-mix(in srgb, var(--vcc-pv-charge) 48%, var(--vcc-text)); }
      .vcc-header :is([data-action="discharge"], [data-feed-in="reduced"]) {
        color: color-mix(in srgb, var(--vcc-warning) 54%, var(--vcc-text));
      }
      #status-details {
        order: 2; flex: 1 0 100%; margin: 0; border-top: 1px solid var(--vcc-border);
        padding-top: 6px; font-size: 14px; line-height: 1.4;
      }
      #status-details div { display: flex; justify-content: space-between; gap: 8px; padding: 4px 0; }
      #status-details dt { color: var(--vcc-text2); }
      #status-details dd { margin: 0; font-weight: 500; text-align: right; }

      .gx-connection { --mdc-icon-size: 20px; color: var(--vcc-text2); }
      .gx-connection[data-connected="true"] { color: var(--vcc-success); }
      .gx-connection[data-connected="false"] { color: var(--vcc-error); }

      .header-help {
        flex: 0 0 auto; gap: 4px; margin-left: auto;
        display: flex; align-items: center;
      }
      .help-btn {
        background: none; border: 0; padding: 4px; cursor: pointer;
        color: var(--vcc-text2); border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
      }
      .help-btn:hover { color: var(--vcc-accent); background: rgba(0,0,0,0.06); }
      .help-btn ha-icon { --mdc-icon-size: 20px; }

      @container vcc-summary (max-width: 305px) {
        .header-summary strong { font-size: 12px; gap: 3px; }
        .header-summary ha-icon { --mdc-icon-size: 14px; }
      }
      @container vcc-summary (max-width: 148px) {
        .header-summary .feed-word { display: none; }
      }
      @container vcc-summary (max-width: 118px) {
        .header-summary ha-icon { display: none; }
      }
      /* Leave room for both message icons and a long recovery target. */
      @container (max-width: calc(274px + 6em)) {
        .vcc-header:has(.message-button) .header-title[aria-expanded="false"] + .header-summary {
          order: 1; flex-basis: 100%; min-height: 18px; margin-block: -4px;
        }
      }
      @container (max-width: 335px) {
        .header-title { font-size: .9375em; gap: 2px; }
      }
      @container (max-width: 310px) {
        .vcc-header[data-view="diagnostics"] .header-title ha-icon:first-child { display: none; }
      }
      @container vcc-header (max-width: 280px) {
        .header-title ha-icon:first-child,
        .header-summary:has(strong + strong) :is(ha-icon, .feed-word) { display: none; }
        .header-title[aria-expanded="false"] + .header-summary {
          order: 1; flex-basis: 100%; min-height: 18px; margin-block: -4px;
        }
      }

      /* ── Controller messages ──────────────────── */
      .message-status { display: flex; }
      .message-status:empty { position: absolute; }
      .message-button {
        display: inline-flex; align-items: center; justify-content: center; gap: 3px;
        min-width: 32px; min-height: 32px; padding: 4px; border: 0; border-radius: 16px;
        background: none; cursor: pointer;
      }
      .message-button:hover { background: color-mix(in srgb, var(--vcc-text) 6%, transparent); }
      .warning-icon { --mdc-icon-size: 21px; color: #f5bc00; }
      .error-icon {
        --mdc-icon-size: 20px; color: var(--vcc-error); border-radius: 50%;
        background: color-mix(in srgb, currentColor 14%, transparent);
      }
      @media (prefers-reduced-motion: no-preference) {
        .message-button:not(:hover, :focus-visible) ha-icon {
          animation: vcc-pulse 2.6s ease-in-out infinite;
        }
      }
      @keyframes vcc-pulse { 50% { opacity: .58; } }
      .message-dialog {
        width: min(420px, calc(100% - 32px)); max-width: none;
        padding: 0; border: 0; border-radius: 14px; background: var(--vcc-bg);
        box-shadow: 0 12px 48px rgba(0,0,0,.25);
      }
      .message-dialog::backdrop { background: rgba(0,0,0,.4); }
      .message-dialog .vcc-help-dialog {
        width: 100%; padding: 0; gap: 0; overflow: hidden; box-shadow: none; animation: none;
      }
      .message-dialog .vcc-help-header {
        flex: none; padding: 14px 16px; border-bottom: 1px solid var(--vcc-border);
      }
      .message-dialog h2 { font-size: 16px; line-height: 1.4; margin: 0; }
      .control-blocked { font-size: 13px; color: var(--vcc-text2); }
      .message-body {
        display: flex; flex-direction: column; gap: 16px; padding: 16px; overflow: auto;
        overscroll-behavior: contain; overflow-wrap: anywhere; font-size: 14px; line-height: 1.4;
      }
      .message-group h3 {
        display: flex; align-items: center; gap: 8px; margin: 0 0 8px; font-size: inherit;
      }
      .message-group h3 span {
        font-size: 12px; color: var(--vcc-text2); margin-left: auto;
      }
      .message-group ul {
        margin: 0; padding: 0 12px; border-radius: 10px; list-style: none;
        background: color-mix(in srgb, var(--vcc-text) 4%, var(--vcc-bg));
      }
      .message-group li { padding: 10px 0; }
      .message-group li + li { border-top: 1px solid var(--vcc-border); }
      .message-group li strong { display: block; font-size: 13px; font-weight: 600; }
      .message-group li span { color: var(--vcc-text2); }
      .message-body a { color: var(--vcc-accent); font-weight: 500; }
      .message-body p { margin: 0; }

      /* ── Help dialog ─────────────────────────── */
      .vcc-help-overlay {
        position: fixed; inset: 0;
        background: rgba(0,0,0,0.35);
        display: flex; align-items: center; justify-content: center;
        z-index: 9999;
        animation: vcc-help-fade .15s ease-out;
      }
      .vcc-help-dialog {
        box-sizing: border-box;
        background: var(--vcc-bg);
        color: var(--vcc-text);
        border-radius: 10px;
        width: min(420px, calc(100vw - 32px));
        max-height: 80vh;
        overflow: auto;
        padding: 16px;
        display: flex; flex-direction: column; gap: 12px;
        box-shadow: 0 10px 40px rgba(0,0,0,0.3);
        animation: vcc-help-pop .15s ease-out;
      }
      .vcc-help-header {
        display: flex; align-items: center; justify-content: space-between;
        gap: 8px;
      }
      .vcc-help-title { font-weight: 600; font-size: 0.95em; }
      .vcc-help-close {
        background: none; border: 0; cursor: pointer;
        color: var(--vcc-text2); padding: 4px; border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
      }
      .vcc-help-close:hover { background: rgba(0,0,0,0.08); color: var(--vcc-text); }
      .vcc-help-close ha-icon { --mdc-icon-size: 20px; }
      .vcc-help-body {
        font-size: 0.88em; line-height: 1.45;
        color: var(--vcc-text);
        display: flex; flex-direction: column; gap: 12px;
      }
      .vcc-help-section code { overflow-wrap: anywhere; }
      .vcc-help-section { display: flex; flex-direction: column; gap: 6px; }
      .vcc-help-heading {
        margin: 0;
        font-size: 0.78em; font-weight: 600;
        color: var(--vcc-accent);
        text-transform: uppercase; letter-spacing: 0.5px;
        border-bottom: 1px solid var(--vcc-border);
        padding-bottom: 4px;
      }
      .vcc-help-list {
        margin: 0; padding-left: 18px;
        display: flex; flex-direction: column; gap: 4px;
      }
      .vcc-help-list li { font-size: 0.92em; }
      .vcc-help-list li::marker { color: var(--vcc-text2); }
      .vcc-help-limits { display: flex; flex-wrap: wrap; gap: 12px 24px; margin: 0; }
      .vcc-help-limits dt { color: var(--vcc-text2); font-size: 0.85em; }
      .vcc-help-limits dd { margin: 2px 0 0; font-weight: 600; }
      .setting-help-label, .setting-help-icon {
        background: none; border: 0; cursor: pointer; font-family: inherit;
        color: var(--vcc-help-color, #039be5);
      }
      .setting-help-label {
        padding: 2px 0; text-align: left; border-radius: 2px;
        text-decoration: underline dashed var(--vcc-help-color, #039be5);
        text-underline-offset: 3px;
      }
      .setting-help-icon {
        display: inline-flex; align-items: center; justify-content: center;
        flex: 0 0 auto; padding: 4px; border-radius: 50%;
      }
      .setting-help-icon ha-icon { --mdc-icon-size: 20px; }
      .setting-help-icon:hover { background: rgba(3,155,229,0.12); }
      .setting-help-label:focus-visible, .setting-help-icon:focus-visible,
      .vcc-help-close:focus-visible, .help-btn:focus-visible, .message-button:focus-visible, .header-title:focus-visible {
        outline: 2px solid var(--vcc-help-color, #039be5); outline-offset: 3px;
      }
      @keyframes vcc-help-fade { from { opacity: 0; } to { opacity: 1; } }
      @keyframes vcc-help-pop  { from { transform: scale(0.96); opacity: 0; } to { transform: scale(1); opacity: 1; } }

      /* ── Content ───────────────────────────────── */
      .card-content { container-type: inline-size; padding: 12px 16px 16px; }

      .gx-targets { overflow-x: auto; margin: 6px 0; }
      .gx-targets table { width: 100%; border-collapse: collapse; font-size: 0.8em; }
      .gx-targets th, .gx-targets td {
        padding: 5px 3px; border-bottom: 1px solid var(--vcc-border);
        text-align: right; font-variant-numeric: tabular-nums;
      }
      .gx-targets th:first-child { text-align: left; }
      .gx-targets span { display: block; font-weight: normal; color: var(--secondary-text-color); }
      .gx-readings { margin: 4px 0; font-size: 0.9em; }
      .gx-readings div { display: flex; justify-content: space-between; gap: 8px; padding: 3px 0; }
      .gx-readings dd { margin: 0; font-variant-numeric: tabular-nums; text-align: right; }

      /* ── Warning ───────────────────────────────── */
      .warning {
        display: flex; align-items: center; gap: 8px;
        padding: 16px; color: var(--vcc-warning); font-size: 0.9em;
      }
      .warning code {
        background: var(--vcc-border); padding: 2px 6px;
        border-radius: 4px; font-size: 0.9em;
      }

      /* ── Sections ──────────────────────────────── */
      .section { margin-bottom: 16px; }
      .section:last-of-type { margin-bottom: 8px; }
      .section-header {
        display: flex; align-items: center; gap: 6px;
        padding: 6px 0; font-size: 0.8em; font-weight: 600;
        color: var(--vcc-accent); text-transform: uppercase;
        letter-spacing: 0.5px;
        border-bottom: 1px solid var(--vcc-border); margin-bottom: 8px;
      }
      .section-header ha-icon { --mdc-icon-size: 16px; }
      .section-title.setting-help-label {
        font: inherit; letter-spacing: inherit; text-transform: inherit; color: inherit;
      }
      .section-content { display: flex; flex-direction: column; gap: 0px; }

      .fold { border-top: 1px solid var(--vcc-border); }
      .fold > summary, .record-heading {
        display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 500;
        color: var(--vcc-text); line-height: 1.35;
      }
      .fold > summary { cursor: pointer; min-height: 44px; list-style: none; }
      .fold > summary::-webkit-details-marker { display: none; }
      .fold > summary::after {
        content: ''; width: 7px; height: 7px; flex: none; margin: 0 5px 4px auto;
        border: solid var(--vcc-text2); border-width: 0 1.5px 1.5px 0; transform: rotate(45deg);
      }
      .fold[open] > summary::after { transform: rotate(225deg); margin-block: 4px 0; }
      .fold > summary ha-icon, .record-heading ha-icon {
        flex: none; --mdc-icon-size: 18px; color: var(--vcc-accent);
      }
      .fold > summary span { white-space: nowrap; }
      .fold > summary span, .record-heading span {
        margin-left: auto; font-size: 12px; font-weight: 400; color: var(--vcc-text2); text-align: right;
      }
      .recording .fold > summary::after { margin-left: 6px; }

      /* ── Diagnostics ──────────────────────────── */
      .recording {
        font-size: 0.9em; color: var(--vcc-text); line-height: 1.5;
        overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
      }
      .record-panel {
        background: color-mix(in srgb, var(--vcc-accent) 5%, var(--vcc-bg));
        border-radius: 12px; padding: 12px; margin-bottom: 12px;
      }
      .record-heading { font-weight: 600; margin-bottom: 12px; }
      .record-heading span { flex: none; }
      .record-heading .record-live { color: var(--vcc-error); }
      .record-panel progress { display: block; width: 100%; height: 6px; accent-color: var(--vcc-accent); }
      .record-panel p { margin: 4px 0; color: var(--vcc-text2); font-size: 0.9em; }
      .recording label, .record-title, .record-pages, .record-presets {
        display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
        justify-content: space-between; margin: 8px 0;
      }
      .recording input, .recording button, .recording select {
        box-sizing: border-box; min-height: 44px; min-width: 0; max-width: 100%; padding: 6px 10px;
        border: 1px solid var(--vcc-border); border-radius: 8px;
        background: var(--vcc-bg); color: inherit; font: inherit;
      }
      .recording input { width: 7em; }
      .recording input[type=checkbox] { width: 24px; }
      .recording textarea { width: 100%; min-height: 12em; box-sizing: border-box; }
      .recording input[type=text] { flex: 1 1 12em; }
      .record-note { white-space: pre-wrap; overflow-wrap: anywhere; }
      .recording button { font-weight: 500; cursor: pointer; }
      .recording button:hover { border-color: var(--vcc-accent); }
      .recording button:disabled { opacity: 0.5; cursor: default; }
      .recording button[aria-pressed=true], .recording .record-action {
        color: var(--text-primary-color, white); background: var(--vcc-accent); border-color: var(--vcc-accent);
      }
      .recording .record-action { width: 100%; margin: 8px 0 16px; }
      .record-panel :is(input, select) { min-height: 36px; }
      .record-panel label { flex-wrap: nowrap; }
      .record-panel label :is(input, select) { flex-shrink: 0; max-width: 60%; }
      .record-panel input[type=text] { flex: 1 1 8em; }
      @container (max-width: 260px) {
        .record-panel label { flex-wrap: wrap; }
        .record-panel label :is(input, select) { width: 100%; max-width: 100%; }
        .record-panel .record-presets { display: grid; grid-template-columns: repeat(2, 1fr); }
      }
      .record-panel .record-stats {
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 10em), 1fr));
      }
      .record-panel .record-action {
        display: flex; align-items: center; justify-content: center; gap: 6px; --mdc-icon-size: 18px;
        margin: 12px 0 0; min-height: 40px;
      }
      .record-panel .record-marker {
        background: var(--vcc-bg); color: var(--vcc-text); border-color: var(--vcc-border);
      }
      .record-presets { gap: 4px; }
      .record-presets button { flex: 1 0 auto; padding: 4px; min-height: 34px; }
      .record-presets button[aria-pressed=true] {
        color: var(--vcc-text); background: color-mix(in srgb, var(--vcc-accent) 15%, var(--vcc-bg));
      }
      .record-pages button { min-width: 44px; font-size: 1.3em; }
      .record-pages { display: grid; grid-template-columns: auto 1fr auto; gap: 4px; }
      .record-pages label { flex-wrap: nowrap; gap: 4px; justify-content: center; min-width: 0; }
      .record-pages input { width: 5.2em; padding: 2px; }
      .recording .section-header { justify-content: space-between; flex-wrap: wrap; }
      .recording .section-header span { text-transform: none; letter-spacing: normal; color: var(--vcc-text2); }
      .recording article { border-bottom: 1px solid var(--vcc-border); padding-bottom: 10px; }
      .record-title strong { flex: 1 1 12em; }
      .record-stats {
        display: grid; gap: 6px 16px; margin: 8px 0;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 12em), 1fr));
      }
      .record-stats div { display: flex; flex-wrap: wrap; gap: 4px; justify-content: space-between; }
      .recording details:not(.fold) { border-top: 1px solid var(--vcc-border); padding: 2px 0; }
      .recording details:not(.fold) > summary { display: flex; padding: 10px 0; gap: 6px; cursor: pointer; }
      .recording details:not(.fold) > summary::before { content: '▸'; }
      .recording details:not(.fold)[open] > summary::before { content: '▾'; }
      .recording summary strong { margin-left: auto; text-align: right; }
      .recording [role=alert] { color: var(--vcc-error); }
      .plot-key, .plot-axis {
        display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 12px;
        margin: 8px 0 4px; font-size: .9em;
      }
      .plot-area .plot-key, .plot-axis { position: relative; z-index: 1; background: var(--vcc-bg); }
      .plot-key i {
        display: inline-block; width: .75em; height: .75em; margin-right: 4px; border-radius: 2px;
      }
      .plot-findings {
        display: grid; gap: 6px; max-height: 16em; overflow-y: auto; margin-bottom: 12px;
      }
      .plot-findings button { text-align: left; }
      .plot-findings button[aria-current=true] { border-color: var(--vcc-accent); }
      [data-severity="critical"] { border-left: 4px solid var(--vcc-error); padding-left: 6px; }
      [data-severity="warning"] { border-left: 4px solid var(--vcc-warning); padding-left: 6px; }
      [data-severity="observation"] { border-left: 4px solid var(--vcc-info); padding-left: 6px; }
      .plot-area { position: relative; cursor: crosshair; user-select: none; overflow: hidden; }
      .plot { display: block; width: 100%; height: 64px; background: var(--secondary-background-color, #8080800d); }
      .plot.bands { height: 10px; }
      .plot.markers { height: 50px; }
      .plot.markers rect { cursor: pointer; }
      .plot-cursor, .plot-gap { position: absolute; inset-block: 0; pointer-events: none; }
      .plot-cursor {
        width: 2px; margin-left: -1px; background: var(--vcc-text); box-shadow: 0 0 0 1px var(--vcc-bg); opacity: .7;
      }
      .plot-gap { background: currentColor; opacity: .12; min-width: 1px; }
      .plot-axis { justify-content: space-between; }
      .recording .plot-slider { width: 100%; margin: 0; padding: 0; accent-color: var(--vcc-accent); }

      /* ── Control rows ──────────────────────────── */
      .control-row {
        display: flex; align-items: center;
        justify-content: space-between;
        min-height: 36px; gap: 12px;
      }
      .control-row.slider-row {
        flex-direction: column;
        align-items: stretch;
        gap: 2px;
        min-height: auto;
      }
      .control-label {
        font-size: 0.88em; color: var(--vcc-text); flex-shrink: 0;
        width: 180px;
      }
      .control-label.setting-help-label, .blocked-label.setting-help-label {
        color: var(--vcc-text);
      }
      .control-row.slider-row > .control-label {
        width: auto;
      }
      .control-row.toggle-row > .control-label {
        flex: 1; width: auto; text-align: right;
      }
      .control-row.toggle-pair {
        gap: 16px;
      }
      .overview-toggle-row {
        display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px;
      }
      .toggle-pair-item {
        display: flex; align-items: center; gap: 8px;
        flex: 1 1 0; min-width: 0;
      }
      .toggle-pair-item > .control-label {
        flex: 1; width: auto; text-align: right;
      }
      @container (max-width: 325px) {
        .control-row.toggle-pair { flex-direction: column; align-items: stretch; gap: 0; }
        .overview-toggle-row { grid-template-columns: 1fr; gap: 0; }
        .toggle-pair-item, .control-row.toggle-row { flex: auto; min-height: 40px; }
        .toggle-pair-item > .control-label,
        .control-row.toggle-row:not(.relative-mode-toggle) > .control-label { text-align: left; }
      }
      .auto-mode-toggles {
        display: flex; flex-wrap: wrap; align-items: flex-start; gap: 0 16px;
      }
      .auto-mode-toggles > div { flex: 1 1 auto; }
      .relative-mode-toggle { justify-content: flex-end; gap: 8px; }
      .control-row.relative-mode-toggle > .control-label { flex: 0; }

      /* ── Mode selector ─────────────────────────── */
      .gx-recovery {
        display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
        margin-bottom: 12px; font-size: 0.9em; color: var(--vcc-text2);
      }
      .gx-recovery .mode-btn { font-size: inherit; color: var(--vcc-accent); }
      .mode-group {
        container-type: inline-size;
        display: flex; gap: 4px; flex-wrap: wrap; margin-bottom: 8px;
      }
      .mode-btn {
        display: flex; align-items: center; gap: 4px;
        padding: 6px 10px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-size: 0.78em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .mode-btn ha-icon { --mdc-icon-size: 16px; flex: none; }
      .mode-btn:hover:not(:disabled) { border-color: var(--vcc-accent); color: var(--vcc-accent); }
      .mode-btn:disabled { cursor: not-allowed; opacity: 0.5; }

      .mode-btn[data-mode="off"].active            { background: rgba(158,158,158,0.12); border-color: var(--vcc-disabled); color: var(--vcc-disabled); font-weight: 600; }
      .mode-btn[data-mode="auto"].active            { background: rgba(33,150,243,0.12);  border-color: var(--vcc-info);     color: var(--vcc-info);     font-weight: 600; }
      .mode-btn[data-mode="manual"].active          { background: rgba(255,152,0,0.12);   border-color: var(--vcc-warning);  color: var(--vcc-warning);  font-weight: 600; }
      .mode-btn[data-mode="force_charge"].active    { background: rgba(76,175,80,0.12);   border-color: var(--vcc-success);  color: var(--vcc-success);  font-weight: 600; }
      .mode-btn[data-mode="force_discharge"].active { background: rgba(244,67,54,0.12);   border-color: var(--vcc-error);    color: var(--vcc-error);    font-weight: 600; }

      @container (max-width: 490px) {
        .mode-group .mode-btn { flex: 1 0 29%; justify-content: center; padding: 6px 4px; }
        .mode-group .mode-btn[data-mode^="force_"] { flex-basis: 45%; }
      }

      /* ── Status row ────────────────────────────── */
      .status-row { display: flex; gap: 16px; flex-wrap: wrap; }
      .status-item {
        display: flex; align-items: center; gap: 4px;
        font-size: 0.88em; color: var(--vcc-text2);
      }
      .status-item ha-icon { --mdc-icon-size: 16px; }
      .toggle-tooltip { display: inline-flex; }
      .toggle-tooltip[title] ha-switch { pointer-events: none; }

      .setpoint-result, .calculation-terms { font-variant-numeric: tabular-nums; }
      .setpoint-result strong { font-weight: 600; }
      .setpoint-header .setpoint-result {
        margin-inline-start: auto; font-size: 1.25em; letter-spacing: normal; white-space: nowrap;
      }
      @container (max-width: 17em) {
        .setpoint-header { font-size: min(0.8em, 5.8cqi); letter-spacing: normal; }
        .setpoint-header ha-icon { display: none !important; }
        .setpoint-header .setpoint-result { font-size: 1em; }
      }
      .setpoint-calculation .setpoint-result {
        padding-bottom: 10px; font-size: 1.15em; border-bottom: 1px solid var(--vcc-border);
      }
      .calculation-terms { display: grid; gap: 10px; margin: 10px 0 0; }
      .calculation-term {
        display: grid; grid-template-columns: minmax(0, 1fr) auto; column-gap: 12px;
        align-items: center; overflow-wrap: anywhere;
      }
      .calculation-term dd { margin: 0; }
      .calculation-term dd:first-of-type { grid-column: 2; grid-row: 1 / 3; font-weight: 600; }
      .calculation-detail { font-size: 0.85em; color: var(--vcc-text2); }
      :is(.setpoint-result, .calculation-term)[data-direction="idle"] { color: var(--vcc-text2); }
      :is(.setpoint-result, .calculation-term)[data-direction="charge"] { color: var(--vcc-success); }
      :is(.setpoint-result, .calculation-term)[data-direction="discharge"] { color: var(--vcc-error); }
      .calculation-term dt { color: var(--vcc-text); }
      .calculation-unavailable { padding-top: 10px; color: var(--vcc-text2); }

      /* ── Price formulas ──────────────────────────── */
      .price-formula-field {
        display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: center;
        gap: 8px; margin: 6px 0;
      }
      .price-formula-field small { grid-column: 1 / -1; color: var(--vcc-error); }
      .price-formula-field input[aria-invalid="true"] { border-color: var(--vcc-error); }
      .price-formula-field input {
        box-sizing: border-box; min-width: 0; width: 100%; min-height: 36px;
        padding: 4px 8px; font: inherit; color: var(--vcc-text);
        background: var(--vcc-bg); border: 1px solid var(--vcc-border); border-radius: 6px;
      }
      .price-formula-field input:focus-visible { outline: 2px solid var(--vcc-accent); }

      /* ── Slider ────────────────────────────────── */
      .slider-wrap {
        display: flex; align-items: center; gap: 8px;
        flex: 1; min-width: 0;
      }
      .slider-container {
        position: relative; flex: 1; min-width: 0;
        display: flex; align-items: center;
      }
      .slider-tooltip {
        position: absolute; bottom: 100%; margin-bottom: 6px;
        transform: translateX(-50%);
        background: var(--vcc-text, #212121); color: var(--vcc-bg, #fff);
        padding: 3px 8px; border-radius: 4px;
        font-size: 0.75em; font-weight: 600; white-space: nowrap;
        pointer-events: none; z-index: 1;
      }
      .slider-tooltip::after {
        content: ''; position: absolute;
        top: 100%; left: 50%; transform: translateX(-50%);
        border: 4px solid transparent;
        border-top-color: var(--vcc-text, #212121);
      }
      .slider-container input[type="range"] {
        flex: 1; min-width: 0; height: 4px; width: 100%;
        -webkit-appearance: none; appearance: none;
        background: var(--vcc-border); border-radius: 2px; outline: none;
        touch-action: none;
      }
      .slider-container input[type="range"]::-webkit-slider-thumb {
        -webkit-appearance: none; width: 16px; height: 16px;
        border-radius: 50%; background: var(--vcc-accent);
        cursor: pointer; border: 2px solid var(--vcc-bg);
        box-shadow: 0 1px 3px rgba(0,0,0,0.2);
        opacity: 0.5; transition: opacity 0.2s, transform 0.2s;
      }
      .slider-container input[type="range"].unlocked::-webkit-slider-thumb {
        opacity: 1; transform: scale(1.3);
      }
      .slider-container input[type="range"]::-moz-range-thumb {
        width: 12px; height: 12px; border-radius: 50%;
        background: var(--vcc-accent); cursor: pointer;
        border: 2px solid var(--vcc-bg);
        box-shadow: 0 1px 3px rgba(0,0,0,0.2);
        opacity: 0.5; transition: opacity 0.2s, transform 0.2s;
      }
      .slider-container input[type="range"].unlocked::-moz-range-thumb {
        opacity: 1; transform: scale(1.3);
      }
      .slider-container input[type="range"]:disabled {
        background: var(--vcc-disabled); cursor: not-allowed;
      }
      .slider-container input[type="range"]:disabled::-webkit-slider-thumb {
        background: var(--vcc-disabled); cursor: not-allowed;
      }
      .slider-container input[type="range"]:disabled::-moz-range-thumb {
        background: var(--vcc-disabled); cursor: not-allowed;
      }
      .slider-hold-progress {
        position: absolute; bottom: -3px; left: 0; right: 0;
        height: 2px; border-radius: 1px; overflow: hidden;
        pointer-events: none;
      }
      .slider-hold-progress::after {
        content: ''; display: block; height: 100%;
        background: var(--vcc-accent); width: 0%;
        border-radius: 1px;
      }
      .slider-hold-progress.active::after {
        width: 100%; transition: width 1s linear;
      }
      .slider-hold-progress.done::after {
        width: 100%; background: var(--vcc-accent);
      }
      .slider-container input:focus-visible { outline: 2px solid var(--vcc-accent); outline-offset: 6px; }
      .slider-row small { color: var(--vcc-text2); }
      .slider-value {
        font-size: 0.82em; font-weight: 500; color: var(--vcc-text);
        min-width: 70px; text-align: right; white-space: nowrap;
      }

      /* ── Hour chips ────────────────────────────── */
      .blocked-group { margin-bottom: 10px; }
      .blocked-group:last-child { margin-bottom: 0; }
      .blocked-label {
        display: block; font-size: 0.82em;
        color: var(--vcc-text2); margin-bottom: 6px;
      }
      .hour-grid {
        display: grid; grid-template-columns: repeat(12, 1fr); gap: 3px;
      }
      .hour-chip {
        display: flex; align-items: center; justify-content: center;
        padding: 4px 0; border: 1px solid var(--vcc-border);
        border-radius: 4px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-size: 0.72em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .hour-chip:hover:not(:disabled) { border-color: var(--vcc-accent); color: var(--vcc-accent); }
      .hour-chip.blocked {
        background: rgba(244,67,54,0.12); border-color: var(--vcc-error);
        color: var(--vcc-error); font-weight: 600;
      }
      .hour-chip.replan {
        background: rgba(33,150,243,0.12); border-color: var(--vcc-info);
        color: var(--vcc-info); font-weight: 600;
      }
      .hour-chip.charge {
        background: rgba(76,175,80,0.12); border-color: var(--vcc-success);
        color: var(--vcc-success); font-weight: 600;
      }
      .hour-chip.pv {
        background: rgba(255,183,77,0.15); border-color: var(--vcc-pv-charge);
        color: var(--vcc-pv-charge); font-weight: 600;
      }
      .hour-chip.discharge {
        background: rgba(255,102,0,0.12); border-color: var(--vcc-warning);
        color: var(--vcc-warning); font-weight: 600;
      }
      .hour-chip:disabled { opacity: .5; cursor: default; }
      @container (max-width: 320px) {
        .hour-grid { grid-template-columns: repeat(8, 1fr); }
      }

      /* ── Plan page tabs ────────────────────────── */
      .plan-container {
        display: flex; flex-direction: column; gap: 12px;
      }
      .plan-page-tabs {
        display: flex; gap: 4px; flex-wrap: wrap; align-items: stretch;
      }
      .plan-page-btn {
        display: flex; align-items: center; gap: 1px;
        padding: 4px 6px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-size: 0.78em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .plan-page-btn:hover { border-color: var(--vcc-accent); color: var(--vcc-accent); }
      .plan-page-btn.active {
        background: rgba(33,150,243,0.12);
        border-color: var(--vcc-info);
        color: var(--vcc-info);
        font-weight: 600;
      }
      .plan-page-btn ha-icon { --mdc-icon-size: 14px; }
      .plan-tab-select {
        background: none; border: none; padding: 2px 4px;
        cursor: pointer; font: inherit; font-weight: 600; color: inherit;
        display: flex; align-items: center;
        max-width: 90px; overflow: hidden;
        text-overflow: ellipsis; white-space: nowrap;
      }
      .plan-tab-check {
        display: flex; align-items: center;
        color: inherit; opacity: 0.55;
      }
      .plan-tab-check.checked { opacity: 1; color: var(--vcc-success); }
      .plan-tab-add { font-weight: 700; }

      /* ── Fixed plan editor ─────────────────────── */
      .fixed-plan-editor {
        display: flex; flex-direction: column; gap: 10px;
      }
      .fixed-plan-header {
        display: flex; align-items: center; justify-content: space-between;
      }
      .fixed-plan-title-row {
        display: flex; align-items: center; gap: 4px;
        min-width: 0;
      }
      .fixed-plan-title {
        font-size: 0.95em; font-weight: 600; color: var(--vcc-text);
        overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      }
      .plan-name-pen,
      .plan-name-confirm,
      .plan-name-cancel {
        display: flex; align-items: center;
        padding: 2px; border: none; background: none;
        color: var(--vcc-text2); cursor: pointer;
      }
      .plan-name-pen:hover { color: var(--vcc-accent); }
      .plan-name-confirm:hover { color: var(--vcc-success); }
      .plan-name-cancel:hover { color: var(--vcc-error); }
      .plan-name-pen ha-icon,
      .plan-name-confirm ha-icon,
      .plan-name-cancel ha-icon { --mdc-icon-size: 16px; }
      .plan-name-input {
        font: inherit; font-size: 0.95em; font-weight: 600;
        color: var(--vcc-text); background: none;
        border: 1px solid var(--vcc-border); border-radius: 6px;
        padding: 4px 8px; width: 130px; min-width: 0;
      }
      .plan-name-input:focus {
        outline: none; border-color: var(--vcc-accent);
      }
      .fixed-plan-actions {
        display: flex; gap: 6px; align-items: center;
      }
      .fixed-plan-activate {
        display: flex; align-items: center; gap: 4px;
        padding: 5px 10px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-size: 0.78em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .fixed-plan-activate ha-icon { --mdc-icon-size: 16px; }
      .fixed-plan-activate:hover { border-color: var(--vcc-success); color: var(--vcc-success); }
      .fixed-plan-activate.checked {
        background: rgba(76,175,80,0.12); border-color: var(--vcc-success);
        color: var(--vcc-success); font-weight: 600;
      }
      .fixed-plan-remove {
        display: flex; align-items: center;
        padding: 5px 8px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-family: inherit;
        transition: all 0.15s ease;
      }
      .fixed-plan-remove ha-icon { --mdc-icon-size: 16px; }
      .fixed-plan-remove:hover { border-color: var(--vcc-error); color: var(--vcc-error); }
      .fixed-plan-hint {
        font-size: 0.75em; color: var(--vcc-text2);
      }

      /* ── Action buttons ────────────────────────── */
      .actions {
        display: flex; gap: 8px; padding-top: 8px; flex-wrap: wrap;
      }
      .action-btn {
        display: flex; align-items: center; gap: 6px;
        padding: 8px 14px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text);
        cursor: pointer; font-size: 0.82em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .action-btn:hover { background: rgba(0,0,0,0.04); }
      .action-btn.primary {
        background: var(--vcc-accent); border-color: var(--vcc-accent); color: #fff;
      }
      .action-btn.primary:hover { opacity: 0.9; }
      .action-btn ha-icon { --mdc-icon-size: 16px; }

      /* ── Plan chart ────────────────────────────── */
      .plan-chart-container {
        display: flex; flex-direction: column; gap: 12px;
      }
      .plan-chart {
        display: block; width: 100%; height: auto; min-width: 0;
        font-family: inherit;
      }
      .plan-price-plots { display: flex; flex-direction: column; gap: 6px; }
      .plan-price-plot-title { font-size: 0.8em; font-weight: 600; color: var(--vcc-text2); }
      .plan-axis-label {
        font-size: 16px;
        fill: var(--vcc-text2, #757575);
      }
      .plan-axis-unit {
        font-size: 15px;
        fill: var(--vcc-text2, #757575);
      }
      .plan-threshold-label {
        font-size: 11px;
        font-weight: 700;
      }
      .threshold-line-group {
        cursor: grab; touch-action: none;
        -webkit-user-select: none; user-select: none;
      }
      .threshold-hit-area,
      .threshold-visible-line,
      .plan-threshold-label {
        touch-action: none;
        -webkit-user-select: none; user-select: none;
      }
      .threshold-hit-area {
        pointer-events: stroke;
      }
      .threshold-line-group .threshold-visible-line {
        transition: stroke-width 0.2s;
      }
      .threshold-line-group.threshold-holding .threshold-visible-line {
        stroke-width: 2.5;
        animation: threshold-pulse 1s linear;
      }
      .threshold-line-group.threshold-unlocked .threshold-visible-line {
        stroke-width: 3;
      }
      .threshold-line-group.threshold-unlocked {
        cursor: ns-resize;
      }
      :host(.threshold-drag-active) .plan-chart-container {
        touch-action: none;
      }
      @keyframes threshold-pulse {
        0% { stroke-opacity: 0.5; }
        100% { stroke-opacity: 1; }
      }
      .plan-current-hour {
        font-weight: 700;
        fill: var(--vcc-accent, #03a9f4);
      }
      .plan-bar-group {
        cursor: pointer;
      }
      .plan-bar-group[data-past="true"] {
        cursor: default;
      }
      .plan-bar-group:focus-visible, .plan-picker-btn:focus-visible {
        outline: 2px solid var(--vcc-accent, #03a9f4);
        outline-offset: 2px;
      }
      .plan-bar-hit {
        pointer-events: all;
      }
      .plan-pv-column {
        pointer-events: none;
      }
      .plan-hour-tooltip { pointer-events: none; }
      .plan-hour-details {
        box-sizing: border-box; width: max-content; max-width: 100%; padding: 5px 8px;
        background: var(--vcc-bg, #fff); color: var(--vcc-text, #212121);
        border: 1px solid var(--vcc-border, #ddd); border-radius: 5px;
        font-size: 12px; line-height: 1.25; font-variant-numeric: tabular-nums;
        display: flex; flex-direction: column; gap: 2px;
      }
      .plan-price-details { padding: 4px 6px; font-size: 14px; line-height: 1.12; }
      .plan-price-details table { border-collapse: collapse; font: inherit; white-space: nowrap; }
      .plan-price-details :is(th, td) { padding: 0 7px 0 0; text-align: right; }
      .plan-price-details :is(th, td):last-child { padding: 0; text-align: left; }
      .vcc-help-dialog.plan-picker { width: min(340px, calc(100vw - 24px)); padding: 8px; gap: 4px; }
      .plan-picker [role="status"] { margin: 0; font-size: .78em; line-height: 1.3; color: var(--vcc-text2); }
      .plan-picker-periods, .plan-picker-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px; }
      .plan-picker-actions { grid-template-columns: repeat(4, minmax(0, 1fr)); }
      .plan-picker button { min-height: 44px; font: inherit; font-size: .85em; cursor: pointer; }
      .plan-picker .vcc-help-close { min-width: 44px; flex-shrink: 0; }
      .plan-picker-period, .plan-picker-btn {
        border: 1px solid var(--vcc-border); border-radius: 6px;
        background: var(--vcc-card-bg, var(--card-background-color, #fff)); color: var(--vcc-text); padding: 4px;
      }
      .plan-picker-period { display: flex; flex-direction: column; justify-content: center; gap: 2px; text-align: left; }
      .plan-picker-period span { font-size: .85em; line-height: 1.3; }
      @media (max-width: 359px) { .plan-picker-actions { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
      .plan-picker-period[aria-pressed="true"] { border-color: var(--vcc-accent); box-shadow: inset 0 0 0 1px var(--vcc-accent); background: var(--vcc-accent-light, rgba(3,169,244,.12)); }
      .plan-picker button:disabled { opacity: .5; cursor: default; }
      .plan-picker button:focus-visible { outline: 2px solid var(--vcc-accent); outline-offset: 2px; }
      .plan-picker-btn[data-action="charge"] { border-color: var(--vcc-success); }
      .plan-picker-btn[data-action="pv_charge"] { border-color: var(--vcc-pv-charge); }
      .plan-picker-btn[data-action="discharge"] { border-color: var(--vcc-warning); }
      .plan-legend-dialog {
        padding: 0; border: 0; border-radius: 10px; background: transparent;
        max-width: none; box-shadow: 0 10px 40px rgba(0,0,0,.3);
      }
      .plan-legend-dialog::backdrop { background: rgba(0,0,0,.35); }
      .plan-legend-dialog .vcc-help-dialog { width: min(320px, calc(100vw - 32px)); box-shadow: none; }
      .plan-legend-dialog .plan-legend-item { gap: 10px; }
      .plan-legend-dialog .plan-legend-dot { box-sizing: border-box; width: 16px; height: 16px; }
      .plan-legend {
        display: flex; flex-wrap: wrap; gap: 12px;
        justify-content: center;
        font-size: 0.78em; color: var(--vcc-text2);
      }
      .plan-legend-item {
        display: flex; align-items: center; gap: 4px;
      }
      .plan-legend-dot {
        width: 10px; height: 10px; border-radius: 2px;
        flex-shrink: 0;
      }
      .plan-legend-dot-hatched {
        background:
          repeating-linear-gradient(
            135deg,
            transparent 0 5px,
            var(--legend-hatch, var(--vcc-bg, #fff)) 5px 7px,
            transparent 7px 10px
          ),
          var(--legend-base, var(--vcc-error, #f44336));
      }
      .plan-legend-dot-current {
        background: none;
        border: 1.5px dashed var(--vcc-accent, #03a9f4);
      }
      .plan-legend-line {
        width: 16px; height: 0;
        border-top: 2px dashed;
        flex-shrink: 0;
        align-self: center;
      }
      .plan-chart-label {
        display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 4px 8px;
        font-size: 0.85em;
        font-weight: 600;
        color: var(--vcc-text, #212121);
        padding: 4px 0 0;
      }
      .plan-chart-label-muted {
        color: var(--vcc-text2, #757575);
        font-weight: 400;
        font-style: italic;
      }
      .plan-chart-date {
        font-weight: 400;
        color: var(--vcc-text2, #757575);
        font-size: 0.9em;
      }
      .plan-toolbar {
        display: flex; flex-wrap: wrap; gap: 6px 12px;
        align-items: center;
        justify-content: space-between;
        padding: 0 0 4px;
      }
      .plan-toolbar-right {
        display: flex; flex-wrap: wrap; flex: 1 1 auto;
        justify-content: flex-end;
        align-items: center;
        gap: 8px;
      }
      .plan-last-update {
        margin-right: auto;
        font-size: 0.75em;
        color: var(--vcc-text2, #757575);
      }
      .plan-current-price {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 0.95em;
        color: var(--vcc-text, #212121);
      }
      .plan-current-price ha-icon {
        --mdc-icon-size: 18px;
        color: var(--vcc-text2, #757575);
      }
      .plan-recalc-btn {
        font-size: 0.78em;
        padding: 5px 10px;
      }
      .plan-legend-btn { grid-column: 3; grid-row: 1; font-size: 0.92em; padding: 5px 10px; }
      @container (max-width: 500px) {
        .plan-pv-totals { grid-column: 1 / -1; }
      }
      @container (max-width: 240px) {
        .plan-legend-btn ha-icon { display: none !important; }
      }
      .plan-recalc-btn:hover, .plan-legend-btn:hover {
        border-color: var(--vcc-accent, #03a9f4);
        color: var(--vcc-accent, #03a9f4);
      }
      .plan-controls {
        display: flex;
        align-items: center;
        gap: 0 12px;
        padding: 0 0 4px;
        flex-wrap: wrap;
      }
      .forecast-mode-row {
        display: flex;
        align-items: center;
        justify-content: center;
        flex-wrap: wrap;
        gap: 8px;
        font-size: 0.82em;
        border-top: 1px solid var(--vcc-border, #ddd);
        padding: 8px 0;
      }
      .forecast-mode-row .forecast-status { flex-basis: 100%; text-align: center; }
      .forecast-mode-row .forecast-status:empty { display: none; }
      .forecast-mode-row ha-icon { --mdc-icon-size: 20px; }
      .forecast-status { color: var(--vcc-text2, #757575); font-size: 0.85em; }
      .plan-control-toggle {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 0.82em;
        color: var(--vcc-text, #212121);
        flex: 1 1 auto;
        min-height: 40px;
      }
      .plan-control-toggle ha-icon {
        --mdc-icon-size: 16px;
        color: var(--vcc-text2, #757575);
      }
      .plan-control-label {
        flex: 1;
        color: var(--vcc-text, #212121);
      }

      /* ── Cost chart ────────────────────────────── */
      .history-container {
        display: flex;
        flex-direction: column;
        gap: 12px;
      }
      .history-toolbar {
        display: flex;
        flex-direction: column;
        align-items: stretch;
        gap: 8px;
      }
      .cost-range-group {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 4px;
      }
      .cost-range-btn {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 4px;
        min-width: 0;
        padding: 7px 6px;
        border: 1px solid var(--vcc-border);
        border-radius: 8px;
        background: none;
        color: var(--vcc-text2);
        cursor: pointer;
        font-size: 0.78em;
        font-family: inherit;
        transition: all 0.15s ease;
      }
      .cost-range-btn ha-icon {
        --mdc-icon-size: 16px;
      }
      .cost-range-btn:hover {
        border-color: var(--vcc-accent);
        color: var(--vcc-accent);
      }
      .cost-range-btn.active {
        background: rgba(33,150,243,0.12);
        border-color: var(--vcc-info);
        color: var(--vcc-info);
        font-weight: 600;
      }
      .cost-range-btn span {
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .cost-mode-group {
        display: flex;
        gap: 4px;
      }
      .cost-mode-btn {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 3px;
        padding: 7px 10px;
        border: 1px solid var(--vcc-border);
        border-radius: 8px;
        background: none;
        color: var(--vcc-text2);
        cursor: pointer;
        font-size: 0.78em;
        font-family: inherit;
        transition: all 0.15s ease;
      }
      .cost-mode-btn ha-icon {
        --mdc-icon-size: 16px;
      }
      .cost-mode-btn:hover {
        border-color: var(--vcc-accent);
        color: var(--vcc-accent);
      }
      .cost-mode-btn.active {
        background: rgba(33,150,243,0.12);
        border-color: var(--vcc-info);
        color: var(--vcc-info);
        font-weight: 600;
      }
      .cost-period-nav {
        display: grid;
        grid-template-columns: 34px minmax(0, 1fr) 34px 34px;
        align-items: center;
        gap: 6px;
      }
      .cost-period-btn,
      .cost-refresh-btn {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 34px;
        height: 32px;
        border: 1px solid var(--vcc-border);
        border-radius: 8px;
        background: none;
        color: var(--vcc-text);
        cursor: pointer;
        font-family: inherit;
        transition: all 0.15s ease;
      }
      .cost-period-btn:hover:not(:disabled),
      .cost-refresh-btn:hover {
        border-color: var(--vcc-accent);
        color: var(--vcc-accent);
        background: rgba(0,0,0,0.04);
      }
      .cost-period-btn:disabled {
        opacity: 0.38;
        cursor: default;
        pointer-events: none;
      }
      .cost-period-btn ha-icon,
      .cost-refresh-btn ha-icon {
        --mdc-icon-size: 18px;
      }
      .cost-period-label {
        min-width: 0;
        text-align: center;
        color: var(--vcc-text);
        font-size: 0.88em;
        font-weight: 600;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .cost-summary {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 6px;
      }
      .cost-summary-item {
        min-width: 0;
        padding: 8px 9px;
        border: 1px solid var(--vcc-border);
        border-radius: 8px;
      }
      .cost-summary-item span {
        display: block;
        color: var(--vcc-text2);
        font-size: 0.72em;
        margin-bottom: 2px;
      }
      .cost-summary-item strong {
        display: block;
        color: var(--vcc-text);
        font-size: 0.9em;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .cost-summary-item.cost strong,
      .cost-summary-item.negative strong {
        color: var(--vcc-error);
      }
      .cost-summary-item.revenue strong,
      .cost-summary-item.positive strong {
        color: var(--vcc-success);
      }
      .cost-chart {
        width: 100%;
        height: auto;
        font-family: inherit;
      }
      .cost-axis-label {
        font-size: 16px;
        fill: var(--vcc-text2, #757575);
      }
      .cost-axis-unit {
        font-size: 16px;
        fill: var(--vcc-text2, #757575);
      }
      .cost-bar-group {
        cursor: pointer;
      }
      .cost-bar-tooltip .cost-tooltip-time {
        font-size: 16px;
        font-weight: 600;
        fill: var(--vcc-text, #212121);
      }
      .cost-bar-tooltip .cost-tooltip-cost {
        font-size: 16px;
        font-weight: 700;
        fill: var(--vcc-error, #f44336);
      }
      .cost-bar-tooltip .cost-tooltip-revenue {
        font-size: 16px;
        font-weight: 700;
        fill: var(--vcc-success, #4caf50);
      }
      .cost-loading {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 16px;
        color: var(--vcc-text2);
        font-size: 0.9em;
      }
      .cost-loading ha-icon {
        --mdc-icon-size: 18px;
      }
      @container (max-width: 388px) {
        .cost-range-btn {
          gap: 3px;
          padding: 7px 4px;
          font-size: 0.74em;
        }
        .cost-range-btn ha-icon {
          --mdc-icon-size: 14px;
        }
        .cost-mode-btn {
          padding: 6px 7px;
          font-size: 0.74em;
        }
        .cost-mode-btn ha-icon {
          --mdc-icon-size: 14px;
        }
        .cost-period-nav {
          grid-template-columns: 32px minmax(0, 1fr) 32px 32px;
          gap: 5px;
        }
        .cost-period-btn,
        .cost-refresh-btn {
          width: 32px;
          height: 31px;
        }
        .cost-period-label {
          font-size: 0.82em;
          white-space: normal;
          overflow-wrap: anywhere;
        }
        .cost-summary {
          grid-template-columns: repeat(3, minmax(0, 1fr));
          gap: 4px;
        }
        .cost-summary-item {
          padding: 7px 5px;
        }
        .cost-summary-item span {
          font-size: 0.68em;
        }
        .cost-summary-item strong {
          font-size: 0.78em;
          white-space: normal;
          overflow-wrap: anywhere;
        }
      }
      @container (max-width: 265px) {
        .cost-range-group { grid-template-columns: repeat(2, 1fr); }
        .cost-summary { grid-template-columns: 1fr; }
        .cost-summary-item { display: flex; align-items: center; justify-content: space-between; gap: 4px; }
      }
    `;
  }
}

// ────────────────────────────────────────────────────────────
// Card Editor
// ────────────────────────────────────────────────────────────

class VictronChargeControllerCardEditor extends LitElement {

  static get properties() {
    return {
      hass: { type: Object },
      config: { type: Object },
    };
  }

  setConfig(config) {
    this.config = { ...config };
  }

  _changed(key, value) {
    this.config = { ...this.config, [key]: value };
    this.dispatchEvent(
      new CustomEvent('config-changed', { detail: { config: this.config } }),
    );
  }

  render() {
    if (!this.config) return nothing;
    return html`
      <div class="editor">
        <div class="row">
          <label for="view">View</label>
          <select id="view"
            .value=${this.config.view || 'settings'}
            @change=${(e) => this._changed('view', e.target.value)}
          >
            <option value="overview" ?selected=${this.config.view === 'overview'}>Overview</option>
            <option value="settings" ?selected=${(this.config.view || 'settings') === 'settings'}>Settings</option>
            <option value="plan" ?selected=${this.config.view === 'plan'}>Plan</option>
            <option value="history" ?selected=${this.config.view === 'history'}>History</option>
            <option value="diagnostics" ?selected=${this.config.view === 'diagnostics'}>Diagnostics</option>
          </select>
          <small>Choose which view this card displays</small>
        </div>
      </div>`;
  }

  static get styles() {
    return css`
      .editor { padding: 16px; }
      .row { display: flex; flex-direction: column; margin-bottom: 12px; }
      label { font-size: 0.85em; font-weight: 500; margin-bottom: 4px; color: var(--primary-text-color); }
      input, select {
        padding: 8px; border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 4px; font-size: 0.9em; font-family: inherit;
      }
      small { font-size: 0.75em; color: var(--secondary-text-color); margin-top: 4px; }
    `;
  }
}

// ────────────────────────────────────────────────────────────
// Registration
// ────────────────────────────────────────────────────────────

function defineCardElements() {
  if (!window.customElements.get(CARD_TAG)) {
    window.customElements.define(CARD_TAG, VictronChargeControllerCard);
  }
  if (!window.customElements.get(EDITOR_TAG)) {
    window.customElements.define(EDITOR_TAG, VictronChargeControllerCardEditor);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === CARD_TAG)) {
    window.customCards.push({
      type: CARD_TAG,
      name: 'Victron Charge Controller',
      description: 'Control and monitor your Victron ESS charge controller',
      preview: true,
    });
  }

  console.info(
    `%c VICTRON-CHARGE-CONTROLLER-CARD %c v${CARD_VERSION} `,
    'color: white; background: #03a9f4; font-weight: 700; border-radius: 4px 0 0 4px; padding: 2px 6px;',
    'color: #03a9f4; background: transparent; font-weight: 700; border: 1px solid #03a9f4; border-radius: 0 4px 4px 0; padding: 2px 6px;',
  );
}

async function registerCard() {
  // This module is auto-loaded by the integration via add_extra_js_url, which
  // makes Home Assistant's index page import it in a race with HA's own core
  // bundle. Recent HA frontends replace window.customElements with a scoped
  // custom-element-registry polyfill during boot; elements defined before that
  // swap are stranded in the discarded native registry and Lovelace reports
  // "Custom element doesn't exist". The HA index page sets
  // window.customPanelJS synchronously before extra modules are imported, so
  // its presence tells us we are inside HA and must wait until HA's root
  // element resolves through the *current* registry (i.e. the final registry
  // is installed) before defining ours. window.customElements is re-read on
  // every poll on purpose — a stored reference would keep pointing at the
  // replaced registry.
  if (window.customPanelJS !== undefined || window.hassConnection !== undefined) {
    const deadline = Date.now() + 60000;
    while (!window.customElements.get('home-assistant') && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
  }
  defineCardElements();
}

registerCard();
