import { WebSocketPoller } from '../src/websocket-poller.mjs';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import * as forecast from '../src/solar-forecast.mjs';
import { normalizeView } from '../src/view.mjs';

const source = readFileSync(new URL('../src/victron-charge-controller-card.js', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replace(/registerCard\(\);\s*$/, 'globalThis.Card = VictronChargeControllerCard;');
const template = (strings, ...values) => strings.reduce((text, string, index) => text + string + (values[index] ?? ''), '');

function setup() {
  let now = Date.parse('2026-10-15T00:59:30Z'), nextTimer = 0;
  const timers = new Map(), listeners = new Map(), requests = [];
  let formulaField;
  const document = {
    hidden: false,
    addEventListener: (name, callback) => listeners.set(name, callback),
    removeEventListener: name => listeners.delete(name),
  };
  const context = vm.createContext({
    ...forecast, WebSocketPoller, live: value => value, normalizeView, html: (strings, ...values) => {
      if (strings[0].includes('class="price-formula-field"')) formulaField = { strings, values };
      return template(strings, ...values);
    }, svg: template, css: template, nothing: '', document,
    window: { addEventListener() {}, removeEventListener() {} },
    LitElement: class {
      requestUpdate(...args) { requests.push(args); }
      connectedCallback() {}
      disconnectedCallback() {}
    },
    Date: class extends Date { static now() { return now; } },
    setTimeout: (callback, delay) => { timers.set(++nextTimer, { callback, at: now + delay }); return nextTimer; },
    clearTimeout: id => timers.delete(id),
  });
  vm.runInContext(source, context);
  const card = new context.Card();
  card.setConfig({ view: 'plan', entity_prefix: 'garage' });
  card.hass = { states: {
    'select.garage_control_mode': { state: 'auto' },
    'sensor.garage_last_schedule_update': { state: new Date(now).toISOString() },
  }, config: { time_zone: 'UTC' } };
  const pollerCalls = [];
  card._forecastPoller.setActive = (...args) => pollerCalls.push(args);
  const flush = () => { const rendered = card.render(); card.updated(); return rendered; };
  const connect = () => { card.isConnected = true; card.connectedCallback(); flush(); };
  const visibility = hidden => { document.hidden = hidden; listeners.get('visibilitychange')(); };
  const advance = milliseconds => {
    const target = now + milliseconds;
    while (true) {
      const next = [...timers].filter(([, timer]) => timer.at <= target).sort((a, b) => a[1].at - b[1].at)[0];
      if (!next) break;
      timers.delete(next[0]); now = next[1].at; next[1].callback();
    }
    now = target;
  };
  const push = (states, context = {}) => { card.hass = { ...card.hass, states, ...context }; };
  requests.length = 0;
  return { card, requests, timers, document, connect, visibility, advance, flush, push, pollerCalls, formulaField: () => formulaField, now: () => now };
}

test('Plan stores every hass object but only integration entity identities and context request an update', () => {
  const { card, requests, push } = setup();
  const original = card.hass.states;
  push({ ...original, 'sensor.unrelated': { state: '1' } });
  assert.equal(requests.length, 0);
  const latest = card.hass;
  assert.equal(latest.states['sensor.unrelated'].state, '1');
  push({ ...latest.states, 'sensor.garage_current_price': { state: '0.2' } });
  assert.equal(requests.length, 1, 'entity addition');
  push({ ...card.hass.states, 'sensor.garage_current_price': { state: '0.2' } });
  assert.equal(requests.length, 2, 'replacement with equal content still counts');
  push(original);
  assert.equal(requests.length, 3, 'entity removal');
  push(original, { config: { time_zone: 'Europe/Vienna' } });
  assert.equal(requests.length, 4);
  const connection = { connected: true };
  push(original, { connection });
  connection.connected = false;
  push(original);
  assert.equal(requests.length, 6, 'connection identity and in-place connection status change');
  for (const key of ['locale', 'language']) push(original, { [key]: 'de' });
  assert.equal(requests.length, 8);
});

test('explicit updates survive unrelated HA assignment in either order; other views keep HA updates', () => {
  const { card, requests, push } = setup();
  card.requestUpdate();
  push({ ...card.hass.states, 'sensor.unrelated': { state: '1' } });
  assert.equal(requests.length, 1);
  push({ ...card.hass.states, 'sensor.unrelated': { state: '2' } });
  card.requestUpdate();
  assert.equal(requests.length, 2);
  for (const view of ['overview', 'settings', 'costs']) {
    card.setConfig({ ...card.config, view });
    const before = requests.length;
    push({ ...card.hass.states, 'sensor.unrelated': { state: view } });
    assert.equal(requests.length, before + 1);
  }
});

test('renamed and suffixed entities share one snapshot scan, detect replacement/removal, and reset with config', () => {
  const { card, requests, push } = setup();
  let scans = 0;
  const id = 'sensor.cellar_garage_fixed_plans_2';
  const states = new Proxy({ [id]: { state: '1' }, 'sensor.cellar_garage_charge_plan_2': { state: 'ready' } }, {
    ownKeys: target => { scans++; return Reflect.ownKeys(target); },
  });
  push(states);
  assert.equal(card._eid('sensor', 'fixed_plans'), id);
  assert.equal(card._eid('sensor', 'charge_plan'), 'sensor.cellar_garage_charge_plan_2');
  assert.equal(card._eid('number', 'charge_price_threshold'), 'number.garage_charge_price_threshold');
  card.hass = { ...card.hass };
  assert.equal(scans, 1);
  const before = requests.length;
  push({ ...states, [id]: { state: '2' } });
  assert.equal(requests.length, before + 1);
  push({ 'sensor.garage_fixed_plans_3': { state: '3' } });
  assert.equal(card._eid('sensor', 'fixed_plans'), 'sensor.garage_fixed_plans_3');
  push({ ...card.hass.states, 'sensor.garage_fixed_plans_2': { state: '2' } });
  assert.equal(card._eid('sensor', 'fixed_plans'), 'sensor.garage_fixed_plans_2', 'new preferred alias replaces cached alias');
  card.setConfig({ view: 'plan', entity_prefix: 'shed' });
  push({ 'sensor.shed_fixed_plans_2': { state: '4' } });
  assert.equal(card._eid('sensor', 'fixed_plans'), 'sensor.shed_fixed_plans_2');
  assert.deepEqual(Object.keys(card._entityAliases), ['sensor.shed_fixed_plans']);
});

test('visible Plan refreshes at the next minute, suspends hidden/disconnected, and restores immediately', () => {
  const { card, requests, timers, connect, visibility, advance, flush, pollerCalls } = setup();
  connect();
  assert.equal(timers.size, 1);
  const timer = card._planRefreshTimer;
  flush(); flush();
  assert.equal(card._planRefreshTimer, timer, 'repeated updates keep one minute timer');
  requests.length = 0;
  advance(29999);
  assert.equal(requests.length, 0);
  advance(1);
  assert.equal(requests.length, 1);
  flush();
  assert.equal(timers.size, 1);
  visibility(true);
  assert.equal(timers.size, 0);
  assert.equal(pollerCalls.at(-1)[0], false);
  advance(120000);
  requests.length = 0;
  visibility(false);
  assert.equal(requests.length, 1, 'visibility restoration requests current styling immediately');
  assert.equal(pollerCalls.at(-1)[0], true);
  assert.equal(timers.size, 1);
  card.isConnected = false;
  card.disconnectedCallback();
  assert.equal(timers.size, 0);
  connect();
  assert.equal(timers.size, 1);
  card.setConfig({ view: 'settings' }); flush();
  assert.equal(timers.size, 0);
});

test('Plan drops GX control evidence while hidden or switching HA connections', async t => {
  const { card, connect, visibility, flush, push } = setup();
  const messages = [];
  push(card.hass.states, {
    connection: new EventTarget(),
    callWS: message => new Promise(resolve => messages.push({ message, resolve })),
  });
  connect();
  t.after(() => card.disconnectedCallback());
  assert.deepEqual(JSON.parse(JSON.stringify(messages[0].message)), { type: 'victron_charge_control/gx_control_status' });
  messages[0].resolve({ connected: true, mode: 'manual' });
  await new Promise(setImmediate);
  assert.match(flush(), /mdi:lan-connect/);
  visibility(true);
  visibility(false);
  assert.match(flush(), /GX status unavailable/);
  push(card.hass.states, { connection: new EventTarget() });
  flush();
  messages[2].resolve({ connected: false, mode: 'off' });
  await new Promise(setImmediate);
  messages[1].resolve({ connected: true, mode: 'manual' });
  await new Promise(setImmediate);
  assert.match(flush(), /GX offline/);
});

test('pending actions, fixed hours, names and activation expire at their own ten-second deadlines without HA', () => {
  const { card, timers, connect, advance, flush, now } = setup();
  connect();
  card._pendingPlanActions.first = { action: 'charge', ts: now() };
  card._pendingFixedPlanNames[1] = { value: 'Evening', ts: now() };
  card._pendingFixedPlanHours[1] = { 3: { action: 'charge', ts: now() } };
  card._pendingActiveFixedPlan = { value: 1, ts: now() };
  card._pendingThresholds.charge = { value: 8 };
  flush();
  advance(4000);
  card._pendingPlanActions.second = { action: 'discharge', ts: now() };
  flush();
  advance(5999);
  assert.ok(card._pendingPlanActions.first);
  advance(1);
  assert.equal(card._pendingPlanActions.first, undefined);
  assert.ok(card._pendingPlanActions.second);
  assert.equal(Object.keys(card._pendingFixedPlanNames).length, 0);
  assert.equal(Object.keys(card._pendingFixedPlanHours).length, 0);
  assert.equal(card._pendingActiveFixedPlan, undefined);
  assert.equal(card._pendingThresholds.charge.value, 8, 'threshold pending semantics stay separate');
  flush(); advance(4000); flush();
  assert.equal(Object.keys(card._pendingPlanActions).length, 0);
  assert.equal(timers.size, 1, 'only the minute timer remains');
});

for (const pause of ['hidden', 'disconnected']) test(`pending edits expire on return after ${pause}`, () => {
  const { card, timers, connect, visibility, advance, flush, now } = setup();
  connect();
  card._pendingPlanActions.hour = { action: 'charge', ts: now() };
  flush();
  if (pause === 'hidden') visibility(true);
  else { card.isConnected = false; card.disconnectedCallback(); }
  assert.equal(timers.size, 0);
  advance(11000);
  if (pause === 'hidden') { visibility(false); flush(); }
  else connect();
  assert.equal(Object.keys(card._pendingPlanActions).length, 0);
  assert.equal(timers.size, 1);
});

test('minute refresh updates current/past periods and schedule age without a state push', () => {
  const { card, connect, push, advance, flush } = setup();
  push({ ...card.hass.states, 'sensor.garage_charge_plan': { state: 'ready', attributes: { plan: [
    { date: '2026-10-15', hour: 0, minute: 45, start_time: '2026-10-15T00:45:00Z', end_time: '2026-10-15T01:00:00Z', price: -3, action: 'charge' },
    { date: '2026-10-15', hour: 1, start_time: '2026-10-15T01:00:00Z', end_time: '2026-10-15T01:15:00Z', price: 2, action: 'idle' },
  ] } } });
  connect();
  const before = flush();
  assert.match(before, /Updated: just now/);
  assert.match(before, /class="plan-axis-label plan-current-hour"\s*>00</);
  advance(90000);
  const after = flush();
  assert.match(after, /Updated: 1 min ago/);
  assert.match(after, /class="plan-axis-label plan-current-hour"\s*>01</);
  assert.match(after, /data-past=true/);
});

test('chart arrays contain only this render and release obsolete dates, modes, views, config and disconnect', () => {
  const { card, push, flush } = setup();
  const makeForecast = day => forecast.normalizeForecast({ usable: true, time_zone: 'UTC',
    days: [0, 1].map(offset => ({ date: `2026-10-${day + offset}`, start: `2026-10-${day + offset}T00:00:00Z`, end: `2026-10-${day + offset + 1}T00:00:00Z` })),
    intervals: [{ start: `2026-10-${day}T00:00:00Z`, end: `2026-10-${day}T01:00:00Z`, pv_estimate: 1 }],
  });
  card._solarForecast = makeForecast(15);
  card._setPlanChartMode('pv'); card.render();
  assert.deepEqual(Object.keys(card._chartPeriods), ['solar-2026-10-15', 'solar-2026-10-16']);
  card._solarForecast = makeForecast(16); card.render();
  assert.deepEqual(Object.keys(card._chartPeriods), ['solar-2026-10-16', 'solar-2026-10-17']);
  card._setPlanChartMode('price');
  assert.equal(Object.keys(card._chartPeriods).length, 0);
  const plan = [{ date: '2026-10-16', hour: 1, price: 2 }, { date: '2026-10-17', hour: 1, price: 3 }];
  push({ ...card.hass.states, 'sensor.garage_charge_plan': { state: 'ready', attributes: { plan } } });
  card.render();
  assert.deepEqual(Object.keys(card._chartPeriods), ['today', 'tomorrow']);
  push({ ...card.hass.states, 'sensor.garage_charge_plan': { state: 'ready', attributes: { plan: [plan[0]] } } });
  card.render();
  assert.deepEqual(Object.keys(card._chartPeriods), ['today']);
  card._openPlanPage(1);
  assert.equal(Object.keys(card._chartPeriods).length, 0, 'page navigation clears references before its render');
  card._chartPeriods.stale = plan;
  card._openNewFixedPlan({ 1: {} });
  assert.equal(Object.keys(card._chartPeriods).length, 0, 'new fixed-plan navigation also clears chart references');
  card.render();
  assert.equal(Object.keys(card._chartPeriods).length, 0);
  card._chartPeriods.stale = plan;
  card.setConfig({ view: 'settings' });
  assert.equal(Object.keys(card._chartPeriods).length, 0);
  card._chartPeriods.stale = plan; card.disconnectedCallback();
  assert.equal(Object.keys(card._chartPeriods).length, 0);
  card.setConfig({ view: 'plan', entity_prefix: 'garage' });
  card._planPage = 'auto'; card.isConnected = false;
  flush();
  assert.equal(Object.keys(card._chartPeriods).length, 0, 'a queued Lit update after disconnect does not retain arrays');
});

test('each chart computes hour groups once and a late source removal prevents a cached picker write', () => {
  const { card, push } = setup();
  const plan = [{ date: '2026-10-15', hour: 1, start_time: '2026-10-15T01:00:00Z', end_time: '2026-10-15T02:00:00Z', price: 2 }];
  push({ ...card.hass.states, 'sensor.garage_charge_plan': { state: 'ready', attributes: { plan } } });
  let groups = 0;
  const original = card._planHourGroups;
  card._planHourGroups = function (...args) { groups++; return original.apply(this, args); };
  card.render();
  assert.equal(groups, 1);
  const entry = card._chartPeriods.today[0];
  card._pickerBar = { chartId: 'today', group: original.call(card, [entry])[0] };
  assert.ok(card._currentPickerPeriod(entry));
  const states = { ...card.hass.states };
  delete states['sensor.garage_charge_plan'];
  push(states);
  assert.equal(card._currentPickerPeriod(entry), null, 'source is checked before the queued render');
  const start = Date.parse('2026-10-15T00:00:00Z');
  const charts = forecast.buildForecastCharts({ time_zone: 'UTC', intervals: [], days: [0, 1].map(index => ({
    date: `2026-10-${15 + index}`, start: start + index * 86400000, end: start + (index + 1) * 86400000,
  })) }, plan);
  groups = 0;
  charts.days.forEach(day => card._renderSolarChart(day, charts, 'UTC'));
  assert.equal(groups, 2, 'PV also computes each chart group once');
});

test('Settings sends formula text, uses the latest entity state, and preserves edits after a rejected save', async () => {
  const { card, push, flush, formulaField } = setup();
  card.setConfig({ view: 'settings', entity_prefix: 'garage' });
  const buy = 'text.cellar_garage_buy_price_2';
  const sell = 'text.garage_sell_price';
  const calls = [];
  let rejectSave;
  push({ ...card.hass.states, [buy]: { state: 'price + 5' }, [sell]: { state: '' } }, {
    callService: (domain, service, data) => {
      calls.push([domain, service, { ...data }]);
      if (data.value === 'price / 0') return new Promise((resolve, reject) => { rejectSave = reject; });
    },
  });
  let rendered = flush();
  assert.match(rendered, /Import price formula \(ct\/kWh\)<\/span>\s*<input[^>]*\.value=price \+ 5/);
  assert.match(rendered, /Export price formula \(ct\/kWh\)<\/span>\s*<input[^>]*\?disabled=false placeholder=Market price/);

  const field = (key, label) => card._renderPriceFormulaField(key, label);
  const fire = (name, event) => {
    const { strings, values } = formulaField();
    return values[strings.findIndex(part => part.endsWith('@' + name + '='))](event);
  };
  const edit = value => fire('input', { target: { value } });
  field('sell_price', 'Export price formula');
  edit(' -2,5 ');
  await fire('blur');
  field('buy_price', 'Import price formula');
  edit('  ');
  await fire('blur');
  edit('price / 0');
  const rejected = fire('blur');
  edit(' (price + 3) * 1.25 ');
  push({ ...card.hass.states, [buy]: { state: 'price + 7' } });
  rejectSave(new Error('Invalid price formula. token=leaked-credential'));
  await rejected;
  rendered = flush();
  assert.doesNotMatch(rendered, /leaked-credential/);
  assert.match(rendered, /Service call failed<\/strong><span>Could not save the price formula/);
  assert.match(rendered, /\.value= \(price \+ 3\) \* 1\.25 /);
  field('buy_price', 'Import price formula');
  await fire('blur');
  push({ ...card.hass.states, [buy]: { state: '(price + 3) * 1.25' } });
  assert.match(flush(), /\.value=\(price \+ 3\) \* 1\.25/);
  push({ ...card.hass.states, [buy]: { state: 'price + 9' }, [sell]: { state: '-3' } });
  rendered = flush();
  assert.match(rendered, /\.value=price \+ 9/);
  assert.match(rendered, /\.value=-3/);
  assert.deepEqual(calls, [
    ['text', 'set_value', { entity_id: sell, value: '-2.5' }],
    ['text', 'set_value', { entity_id: buy, value: '' }],
    ['text', 'set_value', { entity_id: buy, value: 'price / 0' }],
    ['text', 'set_value', { entity_id: buy, value: '(price + 3) * 1.25' }],
  ]);

  for (const state of ['unknown', 'unavailable', undefined]) {
    push({ ...card.hass.states, [buy]: state === undefined ? undefined : { state } });
    assert.match(field('buy_price', 'Import price formula'), /\?disabled=true placeholder=Unavailable/);
  }
  assert.equal(calls.length, 4);
});

test('Combined Price keeps shared price-only axes and shows both cutoffs within their limits', () => {
  const { card, push, flush } = setup();
  const buy = 'text.garage_buy_price';
  const sell = 'text.garage_sell_price';
  const chargePlan = 'sensor.garage_charge_plan';
  const today = { date: '2026-10-15', hour: 1, price: 4 };
  const tomorrow = { date: '2026-10-16', hour: 1, price: 2 };
  const states = {
    ...card.hass.states,
    [buy]: { state: '50' },
    [sell]: { state: '-10' },
    [chargePlan]: { state: 'ready', attributes: { plan: [today, tomorrow] } },
    'number.garage_charge_price_threshold': { state: '4' },
  };
  push(states);
  const rendered = flush();
  const axis = [-1, 0.2, 1.4, 2.6, 3.8, 5];
  assert.deepEqual(priceCharts(rendered).map(axisValues), [axis, axis]);
  assert.doesNotMatch(rendered, /class="plan-tariff"/);
  assert.match(rendered, /class="threshold-line-group" data-type="charge"/);
  assert.match(rendered, /class="plan-bar-hit"/);

  push({ ...states, [buy]: { state: '0' }, [sell]: { state: 'price - 5' } });
  assert.equal(flush(), rendered);

  for (const [charge, discharge, lines] of [
    [-1, 5, [['charge', -1], ['discharge', 5]]],
    [5, -1, [['charge', 5], ['discharge', -1]]],
    [4.5, 0, [['charge', 4.5], ['discharge', 0]]],
    [-2, 6, []],
    [6, -2, []],
  ]) {
    push({
      ...states,
      'number.garage_charge_price_threshold': { state: String(charge) },
      'number.garage_discharge_price_threshold': { state: String(discharge) },
    });
    const charts = priceCharts(flush());
    assert.deepEqual(charts.map(axisValues), [axis, axis]);
    assert.deepEqual(charts.map(thresholdLines), [lines, lines]);
  }

  card._solarForecast = forecast.normalizeForecast({
    usable: true, time_zone: 'UTC',
    days: [
      { date: today.date, start: '2026-10-15T00:00:00Z', end: '2026-10-16T00:00:00Z' },
      { date: tomorrow.date, start: '2026-10-16T00:00:00Z', end: '2026-10-17T00:00:00Z' },
    ],
    intervals: [{ start: '2026-10-15T00:00:00Z', end: '2026-10-15T01:00:00Z', pv_estimate: 1 }],
  });
  card._setPlanChartMode('pv');
  const solar = flush();
  assert.match(solar, /PV 10%: unavailable - PV: 1\.0 kWh/);
  assert.doesNotMatch(solar, /class="plan-tariff"/);
  card._setPlanChartMode('price');

  push({ ...states, [chargePlan]: { state: 'ready', attributes: { plan: [today, { ...tomorrow, price: null }] } } });
  assert.match(flush(), /Tomorrow — prices not yet available/);
  push({ ...states, [chargePlan]: { state: 'ready', attributes: { plan: [{ ...today, price: null }] } } });
  assert.match(flush(), /No EPEX price data available/);
  assert.doesNotMatch(flush(), /class="plan-tariff"/);
});

function directionalPlan(date = '2026-10-15') {
  const period = (minute, action, prices) => ({ date, hour: 1, minute, action, ...prices,
    start_time: `${date}T01:${String(minute).padStart(2, '0')}:00Z`,
    end_time: `${date}T${minute === 45 ? '02:00' : `01:${minute + 15}`}:00Z`,
  });
  return [
    period(0, 'charge', { price: 4, import_price: 4, export_price: -5 }),
    period(15, 'discharge', { price: 7, import_price: 10, export_price: 7 }),
    period(30, 'pv_charge', { price: 12, import_price: 0, export_price: 12 }),
    period(45, 'idle', { price: 0, import_price: null, export_price: 0 }),
  ];
}

const priceCharts = rendered => [...rendered.matchAll(/<svg class="plan-chart".*?<\/svg>/gs)].map(match => match[0]);
const axisValues = chart => [...chart.matchAll(/class="plan-axis-label">([^<]+)<\/text>/g)].map(match => Number(match[1]));
const thresholdLines = chart => [...chart.matchAll(/class="threshold-line-group" data-type="([^"]+)"[\s\S]*?class="plan-threshold-label"[^>]*>([^<]+)/g)]
  .map(([, type, cutoff]) => [type, Number(cutoff)]);
const priceBars = chart => [...chart.matchAll(/class="plan-price-bar"\s+x="([^"]+)" y="([^"]+)" width="[^"]+" height="([^"]+)"\s+fill="([^"]+)"/g)]
  .map(([, x, y, height, fill]) => ({ x: Number(x), y: Number(y), height: Number(height), fill }));

test('Formula plots align times and share scales across days by direction, with matching actions and price lines', () => {
  const { card, push, flush } = setup();
  const today = directionalPlan();
  const tomorrow = directionalPlan('2026-10-16');
  tomorrow[0] = { ...tomorrow[0], price: 17, import_price: 17, export_price: -20 };
  const states = {
    ...card.hass.states,
    'text.garage_sell_price': { state: '100' },
    'switch.garage_relative_auto_mode': { state: 'on' },
    'number.garage_charge_price_threshold': { state: '11' },
    'number.garage_discharge_price_threshold': { state: '22' },
    'sensor.garage_charge_plan': { state: 'ready', attributes: {
      price_formula_configured: true, price_reference_min: -20, price_reference_max: 17, plan: [...today, ...tomorrow],
    } },
  };
  push(states);
  const rendered = flush();
  assert.equal((rendered.match(/>Import · Charging<\/div>/g) || []).length, 2);
  assert.equal((rendered.match(/>Export · Discharging<\/div>/g) || []).length, 2);
  const charts = priceCharts(rendered);
  assert.equal(charts.length, 4);
  const [buy, sell, buyTomorrow, sellTomorrow] = charts;
  assert.ok(charts.every(chart => chart.includes('ct/kWh')));
  assert.deepEqual(axisValues(buy), axisValues(buyTomorrow));
  assert.deepEqual(axisValues(sell), axisValues(sellTomorrow));
  assert.ok(Math.max(...axisValues(buy)) >= 17 && Math.max(...axisValues(buy)) < 20);
  assert.equal(Math.min(...axisValues(sell)), -20);
  assert.equal(Math.max(...axisValues(sell)), 16);
  assert.doesNotMatch(rendered, /class="plan-tariff"/);
  assert.match(buy, /data-type="charge"[\s\S]*class="plan-threshold-label"[^>]*>6<\/text>/);
  assert.match(sell, /data-type="discharge"[\s\S]*class="plan-threshold-label"[^>]*>2<\/text>/);
  assert.doesNotMatch(buy, /data-type="discharge"/);
  assert.doesNotMatch(sell, /data-type="charge"/);

  const importBars = priceBars(buy), exportBars = priceBars(sell);
  assert.equal(importBars.length, 3, 'null import is a gap');
  assert.equal(exportBars.length, 4);
  assert.deepEqual(importBars.map(bar => bar.x), exportBars.slice(0, 3).map(bar => bar.x));
  assert.ok(importBars[1].height > importBars[0].height, 'import uses its own price during discharge');
  assert.equal(importBars[2].height, 2, 'zero import stays visible');
  assert.equal(exportBars[3].height, 2, 'zero export stays visible');
  assert.equal(importBars[0].fill, 'var(--vcc-success, #4caf50)');
  assert.equal(importBars[1].fill, 'var(--vcc-disabled, #bdbdbd)');
  assert.equal(exportBars[0].fill, 'var(--vcc-disabled, #bdbdbd)');
  assert.equal(exportBars[1].fill, '#ff6600');
  assert.match(buy, /class="plan-pv-column"/);
  assert.doesNotMatch(sell, /class="plan-pv-column"/);

  const tooltip = chart => chart.match(/<foreignObject.*?<\/foreignObject>/s)?.[0];
  card._onBarClick({}, 'today-charge', 0);
  const importDetails = tooltip(priceCharts(flush())[0]);
  assert.equal((importDetails.match(/ct\/kWh/g) || []).length, 1);
  assert.match(importDetails, /<th>From<\/th><th>Import<\/th><th>Export<\/th><th>Plan<\/th>/);
  for (const cells of [
    ['01:00', '4.00', '-5.00', 'Charging'],
    ['01:15', '10.00', '7.00', 'Discharging'],
    ['01:30', '0.00', '12.00', 'PV Charging'],
    ['01:45', '—', '0.00', 'Idle'],
  ]) assert.ok(importDetails.includes(`<tr>${cells.map(cell => `<td>${cell}</td>`).join('')}</tr>`));
  assert.doesNotMatch(buy, /<title>/);
  assert.match(buy, /Import 4\.00 ct\/kWh · Export -5\.00 ct\/kWh · Charging/);
  card._onBarClick({}, 'today-discharge', 0);
  assert.equal(tooltip(priceCharts(flush())[1]), importDetails);

  const changes = [];
  const beginImportDrag = () => {
    const [chart] = priceCharts(flush());
    const axis = axisValues(chart);
    card._thresholdDrag = {
      type: 'charge', context: { relative: true, min: -20, max: 17, value: '11' },
      scale: { scaleMin: axis[0], scaleMax: axis.at(-1), direction: 'charge' },
    };
  };
  card._finishThresholdDrag = commit => { changes.push(commit); card._thresholdDrag = null; };
  beginImportDrag();
  push({ ...states, 'text.garage_sell_price': { state: '200' } });
  assert.deepEqual(changes, [], 'export formula text preserves an import drag');
  push({ ...card.hass.states, 'text.garage_buy_price': { state: '200' } });
  assert.deepEqual(changes, [], 'import formula text preserves an import drag');
  const planId = 'sensor.garage_charge_plan';
  const updateTomorrowPrice = prices => push({ ...card.hass.states, [planId]: { state: 'ready', attributes: {
    ...states[planId].attributes, plan: [...today, { ...tomorrow[0], ...prices }, ...tomorrow.slice(1)],
  } } });
  updateTomorrowPrice({ export_price: 40 });
  assert.deepEqual(changes, [], 'an export scale change preserves an import drag');
  updateTomorrowPrice({ export_price: 40, import_price: 30 });
  assert.deepEqual(changes, [false], 'an import scale change cancels an import drag before render');

  beginImportDrag();
  push({ ...card.hass.states, 'number.garage_charge_price_threshold': { state: '12' } });
  assert.deepEqual(changes, [false, false], 'an external charge delta edit cancels the drag before render');
});

test('Directional cutoffs use their own price-only scales across both days', () => {
  const { card, push, flush } = setup();
  const plan = [
    { date: '2026-10-15', hour: 1, price: 10, import_price: -10, export_price: 15, action: 'discharge' },
    { date: '2026-10-16', hour: 1, price: 30, import_price: 20, export_price: 35, action: 'charge' },
  ];
  const states = {
    ...card.hass.states,
    'switch.garage_relative_auto_mode': { state: 'on' },
  };
  const publish = (chargeDelta, dischargeDelta, overrides) => push({
    ...states,
    'number.garage_charge_price_threshold': { state: String(chargeDelta) },
    'number.garage_discharge_price_threshold': { state: String(dischargeDelta) },
    'sensor.garage_charge_plan': { state: 'ready', attributes: {
      plan, price_formula_configured: true, price_reference_min: 15, price_reference_max: 23, ...overrides,
    } },
  });
  const importAxis = [-10, -1.7, 6.5, 14.8, 23];
  const exportAxis = [-1, 8.5, 18, 27.5, 37];
  for (const [chargeDelta, dischargeDelta, chargeCutoff, dischargeCutoff] of [
    [34, 23, null, null],
    [33, 22, -10, 37],
    [1, 21, 22, 36],
    [0, -16, 23, -1],
    [34, 10, null, 25],
    [1, 23, 22, null],
    [-1, -17, null, null],
  ]) {
    publish(chargeDelta, dischargeDelta);
    const charts = priceCharts(flush());
    assert.deepEqual(charts.map(axisValues), [importAxis, exportAxis, importAxis, exportAxis]);
    assert.deepEqual(charts.map(thresholdLines), [
      chargeCutoff === null ? [] : [['charge', chargeCutoff]],
      dischargeCutoff === null ? [] : [['discharge', dischargeCutoff]],
      chargeCutoff === null ? [] : [['charge', chargeCutoff]],
      dischargeCutoff === null ? [] : [['discharge', dischargeCutoff]],
    ]);
  }

  publish(1, 21, { price_reference_min: null, price_reference_max: null });
  assert.deepEqual(priceCharts(flush()).map(thresholdLines), [[], [], [], []]);
});

test('Relative cutoff lines pin to the shared endpoints despite floating-point roundoff', () => {
  const { card, push, flush } = setup();
  const plan = ['2026-10-15', '2026-10-16'].map(date => ({
    date, hour: 1, price: 0, import_price: -1.14, export_price: -1.2, action: 'idle',
  }));
  const states = {
    ...card.hass.states,
    'switch.garage_relative_auto_mode': { state: 'on' },
  };
  const cutoffY = chart => Number(chart.match(/<line [^>]*y1="([^"]+)"[^>]*class="threshold-visible-line"/)?.[1]);
  const axisY = chart => [...chart.matchAll(/<text [^>]*y="([^"]+)"[^>]*\s+class="plan-axis-label">/g)]
    .map(([, y]) => Number(y) - 3.5);
  const publish = (referenceMax, chargeDelta, dischargeDelta) => push({
    ...states,
    'number.garage_charge_price_threshold': { state: String(chargeDelta) },
    'number.garage_discharge_price_threshold': { state: String(dischargeDelta) },
    'sensor.garage_charge_plan': { state: 'ready', attributes: {
      plan, price_formula_configured: true, price_reference_max: referenceMax, price_reference_min: -1.2,
    } },
  });

  for (const [referenceMax, chargeDelta, dischargeDelta] of [
    [0.36, 1.5, 2.2],
    [50.03, 51.17, 2.2],
    [0.36, 1.4999999999999998, 2.1999999999999997],
  ]) {
    publish(referenceMax, chargeDelta, dischargeDelta);
    const charts = priceCharts(flush());
    assert.deepEqual(charts.map(thresholdLines), [[['charge', -1.1]], [['discharge', 1]], [['charge', -1.1]], [['discharge', 1]]]);
    for (const [index, chart] of charts.entries()) {
      assert.equal(cutoffY(chart), axisY(chart).at(index % 2 === 0 ? 0 : -1));
    }
  }

  publish(50.03, 51.170001, 2.200001);
  assert.deepEqual(priceCharts(flush()).map(thresholdLines), [[], [], [], []]);
});

test('Split Price pickers use both labeled prices for the same canonical interval', () => {
  const { card, push, flush } = setup();
  const entity = 'sensor.garage_charge_plan';
  const plan = directionalPlan();
  plan[0] = { ...plan[0], action: 'idle', price: 5, import_price: 5, export_price: 100 };
  const publish = (price_formula_configured, periods = plan) => push({ ...card.hass.states,
    [entity]: { state: 'ready', attributes: { price_formula_configured, plan: periods } },
  });
  publish(true);
  flush();
  for (const chartId of ['today-charge', 'today-discharge']) {
    card._openPicker(chartId, 0);
    const picker = card._renderPlanPicker();
    assert.match(picker, /Import 5\.00 ct\/kWh · Export 100\.00 ct\/kWh · Idle/);
    assert.match(picker, /Import unavailable · Export 0\.00 ct\/kWh · Idle/);
    assert.equal(card._pickerBar.selected.size, 4);
    assert.equal(card._currentPickerPeriod(card._pickerBar.rows[0]).price, 5);
  }
  publish(true, plan.slice(1));
  assert.equal(card._currentPickerPeriod(card._pickerBar.rows[0]), null, 'a removed canonical interval cannot be selected');
  assert.doesNotMatch(card._renderPlanPicker(), /Import 5\.00 ct\/kWh · Export 100\.00 ct\/kWh/);

  card._closePicker();
  publish(false);
  flush();
  card._openPicker('today', 0);
  assert.match(card._renderPlanPicker(), /<span>5\.00 ct\/kWh · Idle<\/span>/);
  assert.doesNotMatch(card._renderPlanPicker(), /Import|Export/);
});

test('Price respects the explicit formula flag, missing sides or days even with formula text states', () => {
  const { card, push, flush } = setup();
  const entity = 'sensor.garage_charge_plan';
  const states = {
    ...card.hass.states, 'text.garage_buy_price': { state: '0' }, 'text.garage_sell_price': { state: '0' },
    'number.garage_discharge_price_threshold': { state: '0' },
  };
  const today = directionalPlan().map(({ export_price, ...entry }) => entry);
  const missing = { date: '2026-10-16', hour: 1, action: 'idle' };
  const publish = (attrs, plan = [...today, missing]) => push({ ...states, [entity]: { state: 'ready', attributes: { ...attrs, plan } } });

  for (const attrs of [{}, { price_formula_configured: false }, { price_formula_configured: 'true' }]) {
    publish(attrs, directionalPlan());
    const rendered = flush();
    assert.equal(priceCharts(rendered).length, 1);
    assert.doesNotMatch(rendered, /Import · Charging|Export · Discharging/);
    assert.match(rendered, /fill="#ff6600"/);
  }

  const attrs = { price_formula_configured: true };
  publish(attrs);
  const rendered = flush();
  const [buy, sell] = priceCharts(rendered);
  assert.equal(axisValues(buy).length, 5);
  assert.deepEqual(axisValues(sell), []);
  assert.deepEqual(thresholdLines(sell), []);
  assert.equal(priceBars(sell).length, 0);
  assert.match(rendered, /Export prices unavailable/);
  assert.match(rendered, /Tomorrow — prices not yet available/);
  assert.match(sell, /Import 0\.00 ct\/kWh · Export unavailable · PV Charging/);
  publish(attrs, [missing, { ...missing, date: today[0].date, price: 45 }]);
  assert.match(flush(), /No EPEX price data available/);
  assert.equal(priceCharts(flush()).length, 0);
});

test('A rejected formula stays editable with an inline error after the header alert expires', async () => {
  const { card, connect, push, flush, formulaField, advance, timers } = setup();
  card.setConfig({ ...card.config, view: 'settings' });
  push({ ...card.hass.states, 'text.garage_buy_price': { state: '15' } },
    { callService: async () => { throw new Error('private-error'); } });
  connect();
  const field = () => card._renderPriceFormulaField('buy_price', 'Import price formula');
  const fire = (name, event) => {
    const { strings, values } = formulaField();
    return values[strings.findIndex(part => part.endsWith('@' + name + '='))](event);
  };
  field();
  fire('input', { target: { value: 'price / 0' } });
  await fire('blur');
  flush();
  assert.match(field(), /\.value=price \/ 0/);
  assert.match(field(), /role="alert".*Could not save/);
  assert.doesNotMatch(field(), /private-error/);
  card.isConnected = false;
  card.disconnectedCallback();
  flush();
  assert.equal(timers.size, 0, 'detached cards must not rearm the alert timer');
  advance(7000);
  assert.doesNotMatch(flush(), /Service call failed/);
  assert.match(field(), /Could not save/);
  fire('keydown', { key: 'Escape', preventDefault() {} });
  assert.match(field(), /\.value=15/);
  assert.doesNotMatch(field(), /Could not save/);
});
