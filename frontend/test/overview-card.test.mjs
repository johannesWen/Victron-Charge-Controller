import { createRef, ref } from 'lit/directives/ref.js';
import { WebSocketPoller } from '../src/websocket-poller.mjs';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';
import { normalizeView } from '../src/view.mjs';
import * as forecast from '../src/solar-forecast.mjs';

// Capture real Lit bindings so tests can invoke the rendered control handlers.
const gxEvidenceSource = readFileSync(new URL('../src/gx-evidence.mjs', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replaceAll('export function', 'function').replaceAll('export const', 'const');
const exportSource = readFileSync(new URL('../src/recording-export.mjs', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replace('export class', 'class');
const chartSource = readFileSync(new URL('../src/recording-chart.mjs', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replace('export class', 'class');
const diagnosticsSource = readFileSync(new URL('../src/diagnostics.mjs', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replace('export class', 'class');
const source = readFileSync(new URL('../src/victron-charge-controller-card.js', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '')
  .replace(/registerCard\(\);\s*$/, 'globalThis.Card = VictronChargeControllerCard; globalThis.Editor = VictronChargeControllerCardEditor;');

function setup({ mode = 'auto', charge = 'on', discharge = 'off', prefix = 'garage_victron' } = {}) {
  const templates = [], calls = [];
  const template = (strings, ...values) => {
    const rendered = strings.reduce((text, string, i) => text + string + (typeof values[i] === 'function' ? '' : values[i] ?? ''), '');
    templates.push({ strings, values, rendered });
    return rendered;
  };
  const context = vm.createContext({
    ...forecast, WebSocketPoller, createRef, ref, live: value => value, normalizeView, html: template, svg: template, css: template, nothing: '',
    LitElement: class {
      connectedCallback() { this.isConnected = true; }
      disconnectedCallback() { this.isConnected = false; }
      requestUpdate() {}
      dispatchEvent(event) { this.lastEvent = event; }
    },
    CustomEvent: class { constructor(type, options) { this.type = type; Object.assign(this, options); } },
    document: { addEventListener() {}, removeEventListener() {} },
    window: { removeEventListener() {} }, setTimeout, clearTimeout,
  });
  vm.runInContext(gxEvidenceSource, context);
  vm.runInContext(exportSource, context);
  vm.runInContext(chartSource, context);
  vm.runInContext(diagnosticsSource, context);
  vm.runInContext(source, context);
  const card = new context.Card();
  card.setConfig({ view: ' Overview ', entity_prefix: prefix });
  const states = {};
  for (const [domain, key, state] of [
    ['select', 'control_mode', mode], ['switch', 'charge_allowed', charge],
    ['switch', 'discharge_allowed', discharge], ['sensor', 'current_price', '0.1'],
  ]) if (state !== null) states[`${domain}.${prefix}_${key}`] = { state, attributes: {} };
  states[`sensor.${prefix}_target_setpoint`] = { state: '-450', attributes: { calculation: {
    setting_w: 50, pv_charge_w: 1000, surplus_w: -2000, grid_consumer_w: 500, limits_w: 0,
  } } };
  states[`switch.${prefix}_grid_consumer`] = { state: 'on', attributes: { source_entity: 'sensor.ev_power' } };
  card.hass = { states, callService: async (domain, service, data) => { calls.push([domain, service, data]); } };

  function renderAction(state, attributes) {
    card.hass = { ...card.hass, states: {
      ...states, [`sensor.${prefix}_desired_action`]: { state, attributes },
    } };
    return card.render();
  }

  return { card, browser: context.window, editor: new context.Editor(), templates, calls, states, prefix, renderAction };
}

function binding(node, name) {
  const index = node.strings.findIndex(string => string.endsWith(`${name}=`));
  assert.notEqual(index, -1, `${name} binding exists`);
  return node.values[index];
}
function changeSwitch(node, checked = !binding(node, '.checked')) {
  const input = { checked, disabled: binding(node, '.disabled') };
  binding(node, '@change')({ currentTarget: input });
  return input;
}

test('Switch direction follows the requested state and rejected changes return to the HA value', async () => {
  const { card, calls, templates } = setup();
  card.render();
  for (const toggle of switches(templates).slice(0, 2)) {
    const on = binding(toggle, '.checked');
    changeSwitch(toggle, on);
    assert.deepEqual(calls, [], 'an arrow towards the current state never inverts it');
    card.hass.callService = async (_, service) => { calls.push(service); throw new Error('Rejected'); };
    const input = changeSwitch(toggle, !on);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(input.checked, on);
    assert.deepEqual(calls.splice(0), [on ? 'turn_off' : 'turn_on']);
  }
});

function messageParts(output) {
  const [header, rest] = output.split('<dialog');
  assert.ok(rest, 'message dialog is rendered');
  return { header, dialog: rest.split('</dialog>')[0] };
}
const messageText = output => messageParts(output).dialog.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ');
const modes = templates => templates.filter(node => node.strings.join('').includes('class="mode-btn '));
const switches = templates => templates.filter(node => node.strings.join('').includes('class="toggle-pair-item"'));

async function connectGx(t, status) {
  const fixture = setup();
  const { card } = fixture;
  card.hass = { ...card.hass, callWS: async message => {
    if (message.type === 'victron_charge_control/gx_control_status') return typeof status === 'function' ? status() : status;
    throw new Error('Unsupported request');
  } };
  card.connectedCallback();
  t.after(() => card.disconnectedCallback());
  await new Promise(setImmediate);
  return fixture;
}

test('All five headers show the GX icon without a redundant active status row', async t => {
  const { card, calls } = await connectGx(t, { connected: true, mode: 'auto', latched: false, blocker: null });
  for (const view of ['Overview', 'Plan', 'History', 'Settings', 'Diagnostics']) {
    card.setConfig({ ...card.config, view });
    const output = card.render();
    assert.ok(output.includes(`<span>${view}</span>`));
    assert.match(output, /data-connected=true\s+\.icon=mdi:lan-connect role="img" aria-label=GX online/);
    assert.doesNotMatch(output, /GX connected|Control active|class="gx-status"/);
    if (view === 'Overview') {
      assert.match(output, /Help for Grid Consumer[\s\S]*<details class="fold"[^>]*>\s*<summary>.*GX status<\/summary>/);
    }
  }
  assert.deepEqual(calls, []);
});

test('GX polling drops old data on disconnect and retries read failures without showing private errors', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const { card } = setup();
  const connection = new EventTarget();
  const pending = [];
  card.hass = { ...card.hass, connection, callWS: () => new Promise((resolve, reject) => pending.push({ resolve, reject })) };
  card.connectedCallback();
  t.after(() => card.disconnectedCallback());
  pending[0].resolve({ connected: true, mode: 'auto' });
  await new Promise(setImmediate);
  assert.match(card.render(), /mdi:lan-connect/);
  t.mock.timers.tick(5000);
  connection.dispatchEvent(new Event('disconnected'));
  assert.match(card.render(), /mdi:lan-pending.*GX status unavailable/);
  connection.dispatchEvent(new Event('ready'));
  pending[2].reject(new Error('private-error'));
  pending[1].resolve({ connected: true, mode: 'auto' });
  await new Promise(setImmediate);
  assert.doesNotMatch(card.render(), /private-error|mdi:lan-connect|Control active/);
  t.mock.timers.tick(5000);
  pending[3].resolve({ connected: false, mode: 'off', blocker: 'GX disconnected' });
  await new Promise(setImmediate);
  assert.match(card.render(), /data-connected=false\s+\.icon=mdi:lan-disconnect[\s\S]*Control blocked/);
});

test('A stalled GX status request cannot leave active control on screen indefinitely', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  let status = { connected: true, mode: 'auto' };
  const { card } = await connectGx(t, () => status);
  assert.match(card.render(), /mdi:lan-connect/);
  status = new Promise(() => {});
  t.mock.timers.tick(10000);
  assert.match(card.render(), /mdi:lan-pending.*GX status unavailable/);
});

test('All five titles disclose Idle and Default without hiding controller messages or writing', async t => {
  const { card, states, prefix, calls, templates } = await connectGx(t, { connected: true, mode: 'auto', latched: false });
  states[`sensor.${prefix}_grid_feed_in_status`] = { state: 'default' };
  states[`sensor.${prefix}_desired_action`] = { state: 'idle' };
  states[`sensor.${prefix}_fixed_plans`] = { state: 'ready' };
  const header = () => messageParts(card.render()).header;
  const toggle = () => {
    const title = templates.findLast(node => node.strings.join('').includes('aria-controls="status-details"'));
    binding(title, '@click')();
  };
  for (const view of ['overview', 'settings', 'plan', 'history', 'diagnostics']) {
    card.setConfig({ ...card.config, view });
    const online = { connected: true, mode: 'auto', latched: false };
    card._gxStatus = online;
    const collapsed = header();
    assert.doesNotMatch(collapsed, /message-button/);
    assert.match(collapsed, /aria-expanded=false[\s\S]*id="status-details" \?hidden=true/);
    assert.doesNotMatch(collapsed.split('<dl')[0], /Idle|Default/);
    toggle();
    const expanded = header();
    assert.match(expanded, /aria-expanded=true[\s\S]*id="status-details" \?hidden=false/);
    assert.match(expanded, /Desired action<\/dt>[\s\S]*>Idle<\/dd>[\s\S]*Feed-in limit<\/dt>[\s\S]*>Default<\/dd>/);

    card._gxStatus = { ...online, warnings: { hold: 'GX setting unavailable' } };
    assert.match(header(), /Show messages, 1 warning[\s\S]*mdi:alert/);
    assert.doesNotMatch(header(), /mdi:exclamation-thick|GX setting unavailable/);
    card._gxStatus = { ...online, latched: true, reason: 'GX connection lost', blocker: 'GX connection lost' };
    assert.match(header(), /Show messages, 1 error[\s\S]*mdi:exclamation-thick/);
    assert.doesNotMatch(header(), /mdi:alert|GX connection lost/);
    assert.equal(card.render().match(/GX connection lost/g).length, 1);
    card._gxStatus.cleanup = ['ram'];
    assert.match(header(), /Show messages, 1 error, 1 warning[\s\S]*mdi:exclamation-thick[\s\S]*mdi:alert/);
    assert.doesNotMatch(header(), /Pending cleanup/);
    toggle();
    assert.match(header(), /aria-expanded=false[\s\S]*mdi:exclamation-thick[\s\S]*mdi:alert/);
  }
  assert.deepEqual(calls, []);
});

test('The compact header shows active requests, reduced feed-in and Off independently', async t => {
  const { card, states, prefix, renderAction } = await connectGx(t, { connected: true, mode: 'auto', latched: false });
  const feed = { state: 'default' };
  states[`sensor.${prefix}_grid_feed_in_status`] = feed;
  const summary = (action, attributes) => messageParts(renderAction(action, attributes)).header.split('<dl')[0];
  for (const [action, label] of [['charge', 'Charging'], ['discharge', 'Discharging'], ['pv_charge', 'PV Charging']]) {
    const active = summary(action);
    assert.ok(active.includes(label));
    assert.doesNotMatch(active, /Default|Reduced/);
  }
  feed.state = 'reduced';
  assert.match(summary('idle'), /Reduced feed-in limit/);
  assert.doesNotMatch(summary('idle'), /Idle/);
  assert.match(summary('charge', { soc_recovery_target: 20.5 }), /Recovery 20\.5%[\s\S]*Reduced feed-in limit/);
  feed.state = 'Price unavailable';
  assert.match(messageParts(renderAction('charge')).header, /Charging[\s\S]*mdi:alert/);
  assert.doesNotMatch(summary('charge'), /Default|Reduced/);
  feed.state = 'default';
  card._gxStatus = { connected: true, mode: 'off', latched: false };
  assert.match(summary('idle'), /Control off/);
  assert.doesNotMatch(summary('charge'), /Charging/);
});

test('A service failure stays readable while the dialog is open and clears after expiry', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { card } = setup();
  card.isConnected = true;
  const dialog = { open: false };
  card.renderRoot = { querySelector: () => dialog };
  card.hass.callService = async () => { throw new Error('private-error'); };
  await card._callService('switch', 'turn_on', {});
  const output = card.render();
  assert.match(messageParts(output).header, /mdi:exclamation-thick/);
  assert.doesNotMatch(output, /private-error/);
  dialog.open = true;
  card._lastServiceError.ts -= 6001;
  t.mock.timers.tick(6001);
  assert.match(messageText(card.render()), /Service call failed switch\.turn_on/);
  dialog.open = false;
  assert.doesNotMatch(card.render(), /mdi:exclamation-thick|Service call failed/);
});

test('Unknown actions and unavailable feed-in prices appear only in the message dialog', () => {
  const { card, states, prefix, renderAction } = setup();
  states[`sensor.${prefix}_grid_feed_in_status`] = { state: 'Price unavailable' };
  for (const output of [card.render(), ...['unknown', 'unavailable', 'private-action'].map(
    state => renderAction(state, { soc_recovery_target: 20 }),
  )]) {
    assert.doesNotMatch(messageParts(output).header, /Action unavailable|Price unavailable/);
    assert.match(output, /<span>Action unavailable<\/span>/);
    assert.match(output, /<span>Price unavailable<\/span>/);
    assert.doesNotMatch(output, /private-action|>(Idle|Default)</);
  }
  assert.match(renderAction('blocked'), /<span>Action blocked<\/span>/);
});

test('A control conflict explains the safety stop, cleanup and Repair without exposing its stop ID', async t => {
  const { card } = await connectGx(t, {
    connected: true, mode: 'off', latched: true, conflict: true, stop_id: 'private-id',
    reason: 'Unexpected RAM setpoint confirmed by reread',
    blocker: 'Waiting for the competing RAM override to become inactive',
    cleanup: ['permanent', 'ram', 'hold'], warnings: { hold: 'Cannot verify ownership for discharge release' },
    password: 'private-password', diagnostics: { host: 'private-host' },
  });
  const output = card.render();
  assert.match(output, /Control blocked/);
  assert.match(output, /Safety stop/);
  assert.match(output, /Unexpected RAM setpoint confirmed by reread/);
  assert.match(output, /Waiting for the competing RAM override to become inactive/);
  assert.match(output, /Pending cleanup.*Permanent AC power, RAM grid setpoint, Discharge hold/);
  assert.match(output, /Discharge hold.*Cannot verify ownership for discharge release/);
  const { header, dialog } = messageParts(output);
  assert.match(header, /mdi:exclamation-thick[\s\S]*mdi:alert[\s\S]*mdi:lan-connect/);
  assert.doesNotMatch(header, /Safety stop|Pending cleanup|Control blocked/);
  assert.match(dialog, /Safety stop[\s\S]*Pending cleanup[\s\S]*Cannot verify ownership for discharge release/);
  assert.match(output, /href="\/config\/repairs">Review GX control conflict in Repairs/);
  assert.doesNotMatch(output, /private-/);
});

test('GX migration links to Repairs before entities load, then offers the previous mode Repair', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  let status = { connected: false, mode: 'off', migration_pending: true, resume_mode: 'manual',
    blocker: 'Complete GX setup in Repairs' };
  const { card, states, prefix } = await connectGx(t, () => status);
  const modeId = `select.${prefix}_control_mode`;
  const mode = states[modeId];
  delete states[modeId];
  const pending = card.render();
  assert.match(pending, /data-connected=false\s+\.icon=mdi:lan-disconnect[\s\S]*Control blocked/);
  assert.match(pending, /href="\/config\/repairs">Complete GX setup in Repairs/);
  assert.doesNotMatch(pending, /Review previous mode/);
  states[modeId] = mode;
  status = { connected: true, mode: 'off', migration_pending: false, resume_mode: 'manual' };
  t.mock.timers.tick(5000);
  await new Promise(setImmediate);
  assert.match(card.render(), /href="\/config\/repairs">Review previous mode in Repairs/);
});

test('Stale SOC and a missing phase show their ages and gaps independently of measured battery power', async t => {
  const { card } = await connectGx(t, {
    connected: true, mode: 'off', latched: true, reason: 'Unavailable GX readings: soc',
    blocker: 'Unavailable GX readings: soc', required_unavailable: ['soc'], missing: ['L2', 'grid_power'],
    last_communication: new Date(Date.now() - 7000).toISOString(),
    capabilities: { soc: 'stale', L2: 'missing', grid_power: 'missing', battery_power: 'valid' },
    ages: { soc: 16.4, L2: null, grid_power: null, battery_power: 2 },
    measured: { soc: null, grid_power: null, battery_power: -325 },
  });
  const text = card.render().replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ');
  assert.match(text, /Control blocked/);
  assert.match(text, /Last communication 7 s ago/);
  assert.match(text, /Battery SOC stale · 16 s/);
  assert.match(text, /Phase L2 missing/);
  assert.match(text, /Measured grid power missing/);
  assert.match(text, /Measured battery power -325 W · 2 s/);
  assert.doesNotMatch(text, /Measured grid power 0 W|Battery SOC 0%/);
});

test('Overview distinguishes RAM requests, bounded targets, observed setpoints and measured watts', async t => {
  const { card } = await connectGx(t, {
    connected: true, mode: 'force_charge', measured: { grid_power: 1234, battery_power: 892, soc: 0 },
    observed: { ram: 1870, permanent: 20, feed_in: -1, hold: null, dc_pv: 0 },
    commands: { ram: { requested: 3000, value: 2000, state: 'sent', observation: null } },
    capabilities: { hold: 'inactive' }, ages: { ram: 3 },
  });
  const text = card.render().replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ');
  assert.match(text, /Requested Effective Observed/);
  assert.match(text, /RAM grid setpoint sent 3000 W 2000 W 1870 W · 3 s/);
  assert.match(text, /Permanent AC power .*20 W/);
  assert.match(text, /Maximum feed-in .*Unlimited/);
  assert.match(text, /Discharge hold .*inactive/);
  assert.match(text, /DC PV feed-in .*Off/);
  assert.match(text, /Measured grid power 1234 W/);
  assert.match(text, /Measured battery power 892 W/);
  assert.match(text, /Battery SOC 0%/);
});

test('Command failures remain distinct from later cleanup and the watchdog preserves the failed observation', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const commands = { ram: { requested: 3000, value: 3000, state: 'confirmed' } };
  let status = { connected: true, mode: 'auto', commands, observed: { ram: 3000 } };
  const { card } = await connectGx(t, () => status);
  const read = () => card.render().replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ');
  assert.match(read(), /RAM grid setpoint confirmed 3000 W 3000 W 3000 W/);
  for (const state of ['mismatch', 'timeout', 'failed', 'blocked']) {
    status = { ...status, observed: { ram: 10 },
      commands: { ram: { requested: 3000, value: state === 'blocked' ? null : 3000, state } } };
    t.mock.timers.tick(5000);
    await new Promise(setImmediate);
    assert.ok(read().includes(`RAM grid setpoint ${state} 3000 W ${state === 'blocked' ? '—' : '3000 W'} 10 W`));
  }
  status = { connected: true, mode: 'off', latched: true, reason: 'Two consecutive RAM verification failures',
    commands: { ram: { requested: 0, value: 0, state: 'confirmed' } }, observed: { ram: 0 },
    last_watchdog: { reason: 'Two consecutive RAM verification failures', command: {
      role: 'ram', state: 'mismatch', requested: 3000, value: 3000,
      observation: { state: 'valid', value: 10, age: 1.5 },
    } },
  };
  t.mock.timers.tick(5000);
  await new Promise(setImmediate);
  assert.match(read(), /RAM grid setpoint confirmed 0 W 0 W 0 W/);
  assert.match(read(), /At stop.*mismatch.*3000 W.*10 W/);
});

test('GX guards explain blocked control while unrecognized diagnostic text stays private', async t => {
  const { card } = await connectGx(t, {
    connected: true, mode: 'off', latched: true, blocker: 'Dynamic ESS enabled, Scheduled charge active',
    conflicts: ['Dynamic ESS enabled', 'Scheduled charge active'], reason: 'private-token',
    warnings: { ram: 'private-device', feed_in: 'GX setting unavailable' },
    commands: { ram: { requested: 'private-command', state: 'private-state' } },
  });
  const output = card.render();
  assert.match(output, /Control blocked/);
  assert.match(output, /Dynamic ESS enabled, Scheduled charge active/);
  assert.match(output, /Maximum feed-in.*GX setting unavailable/);
  assert.doesNotMatch(output, /private-/);

  const rows = [
    { ...baseline, kind: 'safety', data: {
      mode: 'off', channels: {}, latched: true, reason: 'private-token', blocker: 'private-blocker',
      guards_clear: false, conflicts: ['Dynamic ESS enabled', 'private-conflict'],
      warnings: { ram: 'private-device', feed_in: 'GX setting unavailable' },
      required_unavailable: ['private-input', 'soc'], cleanup: ['private-role', 'ram'],
    } },
    ...['private-command', 'Verification pending'].map(reason => ({ ...baseline, kind: 'command', data: {
      role: 'ram', transition: 'suppressed', reason, requested: 'private-request',
      measured: { grid_power: baseline.data.grid_power, battery_power: baseline.data.grid_power },
    } })),
  ];
  const { read, control } = await diagnostics(t, message =>
    message.type === recordingType ? catalog : { rows, next_offset: null });
  await control('Inspect')();
  assert.match(read(), /Dynamic ESS enabled.*Battery SOC.*Maximum feed-in.*GX setting unavailable/);
  assert.doesNotMatch(read(), /private-/);
  await control('Recorded row', '@change')({ target: { value: '1' } });
  assert.doesNotMatch(read(), /private-/);
  await control('Recorded row', '@change')({ target: { value: '2' } });
  assert.match(read(), /Verification pending/);
});

test('Overview distinguishes recovery charging from a regular charge slot', () => {
  const { card, states, prefix } = setup();
  const action = { state: 'charge', attributes: { soc_recovery_target: 20.5 } };
  states[`sensor.${prefix}_desired_action`] = action;
  assert.match(card.render(), /SOC recovery charging to 20\.5%/);
  action.state = 'idle';
  action.attributes.soc_recovery_paused_by_max_soc = true;
  assert.match(messageText(card.render()), /SOC recovery to 20\.5% Paused by Max SOC/);
  assert.doesNotMatch(card.render(), /SOC recovery charging/);
  action.attributes.soc_recovery_paused_by_max_soc = false;
  assert.match(messageText(card.render()), /SOC recovery to 20\.5% Awaiting restart/);
  action.attributes.soc_recovery_target = null;
  assert.doesNotMatch(card.render(), /SOC recovery/);
});

test('Overview explains a missing GX minimum alongside a scheduled charge and clears it when recovery resumes', () => {
  const { renderAction } = setup();
  const pauseReason = /SOC recovery paused GX minimum SOC unavailable/;
  const pausedAttributes = { soc_recovery_pause_reason: 'gx_minimum_unavailable' };

  const idle = renderAction('idle', { ...pausedAttributes, soc_recovery_target: null });
  assert.match(idle, />Idle<\/dd>/);
  assert.match(messageText(idle), pauseReason);

  const scheduledCharge = renderAction('charge', pausedAttributes);
  assert.match(scheduledCharge, /<span>Charging<\/span>/);
  assert.match(messageText(scheduledCharge), pauseReason);
  assert.doesNotMatch(scheduledCharge, /SOC recovery charging/);

  const resumed = renderAction('charge', { soc_recovery_target: 20 });
  assert.match(resumed, /SOC recovery charging to 20%/);
  assert.doesNotMatch(messageText(resumed), pauseReason);
});

test('Overview explains a missing battery SOC during startup until recovery resumes or control turns Off', () => {
  const { renderAction, states, prefix } = setup();
  const pauseReason = /SOC recovery to 20% paused battery SOC unavailable/;
  const pausedAttributes = {
    soc_recovery_target: 20, soc_recovery_pause_reason: 'battery_soc_unavailable',
  };

  assert.match(messageText(renderAction('idle', pausedAttributes)), pauseReason);

  const resumed = renderAction('charge', { soc_recovery_target: 20, soc_recovery_pause_reason: null });
  assert.match(resumed, /SOC recovery charging to 20%/);
  assert.doesNotMatch(messageText(resumed), pauseReason);

  states[`select.${prefix}_control_mode`] = { state: 'off', attributes: {} };
  const off = renderAction('idle', pausedAttributes);
  assert.match(off, />Idle<\/dd>/);
  assert.doesNotMatch(off, /SOC recovery/);
});

test('Overview distinguishes recovery pauses at the import ceiling and during a grid meter outage', () => {
  const { renderAction } = setup({ mode: 'manual' });
  const recoveryAttributes = { soc_recovery_target: 20, soc_recovery_pause_reason: null };

  assert.match(renderAction('charge', recoveryAttributes), /SOC recovery charging to 20%/);
  const atImportLimit = renderAction('idle', { ...recoveryAttributes, soc_recovery_pause_reason: 'import_limit_reached' });
  assert.match(messageText(atImportLimit), /SOC recovery to 20% paused grid import limit reached/);
  const gridMeterOutage = renderAction('idle', { ...recoveryAttributes, soc_recovery_pause_reason: 'grid_meter_unavailable' });
  assert.match(messageText(gridMeterOutage), /SOC recovery to 20% paused grid meter unavailable/);

  const resumed = renderAction('charge', recoveryAttributes);
  assert.match(resumed, /SOC recovery charging to 20%/);
  assert.doesNotMatch(resumed, /SOC recovery to 20% paused/);

  const completed = renderAction('pv_charge', { soc_recovery_target: null, soc_recovery_pause_reason: null });
  assert.match(completed, /<span>PV Charging<\/span>/);
  assert.doesNotMatch(completed, /SOC recovery/);
});

test('directional price labels show signed ct/kWh and unavailable rates', () => {
  const { card, states, prefix } = setup();
  const sensor = states[`sensor.${prefix}_current_price`];
  assert.equal(card._currentPricesLabel(), '10.00 ct/kWh');
  sensor.attributes = { import_price_eur_per_kwh: 0, export_price_eur_per_kwh: -0.02 };
  assert.equal(card._currentPricesLabel(), 'Buy 0.00 ct/kWh · Sell -2.00 ct/kWh');
  const [detail] = card._hourPriceDetails({ entries: [{ hour: 10, import_price: 0, export_price: null }] });
  assert.match(detail, /Buy 0.00 ct\/kWh · Sell unavailable/);
});

for (const state of ['on', 'off', 'unknown', 'unavailable', null]) {
  test(`Settings Disable Discharge binds ${state} state and the configured prefix`, () => {
    const { card, templates, calls, states, prefix } = setup();
    const entityId = `switch.${prefix}_disable_discharge`;
    if (state !== null) states[entityId] = { state, attributes: {} };
    states[`number.${prefix}_charge_power`] = { state: '3000', attributes: {} };
    card.setConfig({ ...card.config, view: 'settings' });
    const rendered = card.render();
    const toggle = switches(templates).find(node => binding(node, 'aria-label') === 'Disable Discharge');
    assert.ok(toggle);
    assert.equal(binding(toggle, '.checked'), state === 'on');
    assert.equal(binding(toggle, '.disabled'), !['on', 'off'].includes(state));
    assert.equal(binding(toggle, 'title'), ['on', 'off'].includes(state) ? ''
      : 'Disable Discharge requires the GX maximum discharge power override.');
    assert.equal(binding(toggle, 'tabindex'), ['on', 'off'].includes(state) ? '' : '0');
    const pair = templates.find(node => node.strings.join('').includes('class="control-row toggle-pair"')
      && node.rendered.includes('aria-label=Disable Discharge'));
    assert.equal((pair.rendered.match(/class="toggle-pair-item"/g) || []).length, 2);
    assert.ok(pair.rendered.indexOf('aria-label=Battery Power Control') < pair.rendered.indexOf('aria-label=Disable Discharge'));
    assert.ok(rendered.indexOf('aria-label=Discharge Allowed') < rendered.indexOf('aria-label=Disable Discharge'));
    assert.ok(rendered.indexOf('aria-label=Disable Discharge') < rendered.indexOf('Help for Grid Consumer'));
    assert.ok(rendered.indexOf('Help for Grid Consumer') < rendered.indexOf('Help for Charge Power'));
    assert.equal(calls.length, 0);
    changeSwitch(toggle);
    assert.deepEqual(JSON.parse(JSON.stringify(calls)), ['on', 'off'].includes(state) ? [[
      'switch', state === 'on' ? 'turn_off' : 'turn_on', { entity_id: entityId },
    ]] : []);
  });
}

test('Disable Discharge remains turnable off during an external entity outage and rechecks switch availability', () => {
  const { card, templates, calls, states, prefix } = setup();
  const entityId = `switch.${prefix}_disable_discharge`;
  states[entityId] = { state: 'on', attributes: {} };
  states['number.max_discharge'] = { state: 'unavailable', attributes: {} };
  card._renderControlsView();
  const toggle = switches(templates).find(node => binding(node, 'aria-label') === 'Disable Discharge');
  assert.equal(binding(toggle, '.disabled'), false);
  changeSwitch(toggle);
  assert.equal(calls[0][1], 'turn_off');
  states[entityId].state = 'unavailable';
  changeSwitch(toggle);
  assert.equal(calls.length, 1);
});

test('Disable Discharge opens its existing accessible help dialog with behavior and cleanup limits', () => {
  const { card, templates } = setup();
  card._renderControlsView();
  const label = templates.find(node => node.rendered.includes('aria-label=Help for Disable Discharge'));
  assert.match(label.rendered, /aria-haspopup="dialog"/);
  card._openHelp = topic => { card._helpOpen = true; card._helpTopic = topic; };
  binding(label, '@click')({ currentTarget: {} });
  assert.equal(card._helpTopic.key, 'disable_discharge');
  const rendered = card._renderHelpDialog('settings', 'Settings');
  assert.match(rendered, /role="dialog" aria-modal="true" aria-label=Disable Discharge/);
  for (const text of ['GX maximum discharge power override', '0 W', '5 seconds', 'regular Charge periods and Force Charge', 'Max SOC',
    'Charge Power is 0 W', 'Charge Allowed is off', 'PV Charge is not included', '−1 W', 'watchdog safety check',
    'does not put back the previous limit', 'starts off', 'logged and retried',
    'remembered after a restart or configuration change', 'normal shutdown', 'crash or outage', 'Example:']) {
    assert.ok(rendered.includes(text), text);
  }
  assert.doesNotMatch(card._renderOverviewView(), /Disable Discharge/);
  assert.doesNotMatch(card._renderPlanView(), /Disable Discharge/);
});

test('Overview routes from normalized configuration and shows only the current setpoint beside the controls', () => {
  const { card, calls } = setup();
  const rendered = card.render();
  for (const label of ['Overview', 'Mode', 'Settings', 'Charge Allowed', 'Discharge Allowed', 'Grid Consumer', 'Battery Power Control', 'Grid Setpoint']) {
    assert.ok(rendered.includes(label), label);
  }
  assert.doesNotMatch(rendered, /calculation-terms|Calculation unavailable|setpoint-calculation/);
  assert.match(rendered, /<strong>−450 W<\/strong>/);
  assert.match(rendered, /10\.00 ct\/kWh/);
  assert.doesNotMatch(rendered, /Charge \/ Discharge|Battery Limits|Blocked Hours|Replan Hours|slider-row/);
  assert.equal(card.getCardSize(), 6);
  assert.equal(calls.length, 0);
  card.setConfig({});
  assert.equal(card.config.view, 'settings');
  assert.equal(card.getCardSize(), 12);
});

for (const mode of ['off', 'auto', 'manual', 'force_charge', 'force_discharge']) {
  test(`Overview selects ${mode} through the configured entity prefix`, async t => {
    const { card, templates, calls, prefix } = await recoveryCard(t, { mode });
    card.render();
    const buttons = modes(templates);
    assert.equal(buttons.length, 5);
    assert.equal(buttons.filter(node => binding(node, 'aria-pressed')).length, 1);
    const button = buttons.find(node => binding(node, 'data-mode') === mode);
    assert.equal(binding(button, 'aria-pressed'), true);
    assert.equal(binding(button, '?disabled'), false);
    binding(button, '@click')();
    assert.deepEqual(JSON.parse(JSON.stringify(calls)), [['select', 'select_option', {
      entity_id: `select.${prefix}_control_mode`, option: mode,
    }]]);
  });
}

for (const state of ['on', 'off']) test(`Overview permission switches in ${state} state use their correct services`, () => {
  const { card, templates, calls, prefix } = setup({ charge: state, discharge: state });
  card.render();
  const toggles = switches(templates).filter(node => ['Charge Allowed', 'Discharge Allowed'].includes(binding(node, 'aria-label')));
  assert.equal(toggles.length, 2);
  toggles.forEach(node => {
    assert.equal(binding(node, '.checked'), state === 'on');
    assert.equal(binding(node, '.disabled'), false);
    changeSwitch(node);
  });
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), ['charge_allowed', 'discharge_allowed'].map(key => [
    'switch', state === 'on' ? 'turn_off' : 'turn_on', { entity_id: `switch.${prefix}_${key}` },
  ]));
});

for (const state of [null, 'unknown', 'unavailable']) {
  test(`Overview handles ${state} permissions independently and blocks their handlers`, () => {
    const { card, templates, calls } = setup({ charge: state });
    card.render();
    const toggles = switches(templates);
    assert.equal(binding(toggles[0], '.disabled'), true);
    assert.equal(binding(toggles[1], '.disabled'), false);
    changeSwitch(toggles[0]);
    assert.equal(calls.length, 0);
  });

  test(`Overview blocks mode changes when current mode is ${state}`, () => {
    const { card, templates, calls } = setup({ mode: state });
    const rendered = card.render();
    if (state === null) assert.match(rendered, /entities not found/);
    else {
      for (const button of modes(templates)) {
        assert.equal(binding(button, '?disabled'), true);
        assert.equal(binding(button, 'aria-pressed'), false);
        binding(button, '@click')();
      }
    }
    card._selectMode('force_charge');
    assert.equal(calls.length, 0);
  });
}

test('controls recheck availability if entities become unavailable after rendering', () => {
  const { card, templates, states, calls, prefix } = setup();
  card.render();
  states[`select.${prefix}_control_mode`].state = 'unavailable';
  states[`switch.${prefix}_charge_allowed`].state = 'unavailable';
  binding(modes(templates)[1], '@click')();
  changeSwitch(switches(templates)[0]);
  assert.equal(calls.length, 0);
});

function setupSetpointDetails() {
  const fixture = setup();
  const { card, templates, browser } = fixture;
  card.render();
  const title = templates.find(node => node.rendered.includes('aria-label=Help for Grid Setpoint'));
  browser.addEventListener = () => {};
  card.updateComplete = Promise.resolve();
  binding(title, '@click')({ currentTarget: {} });
  return fixture;
}

test('Grid Setpoint title opens the live calculation in the help dialog without writes', () => {
  const { card, calls } = setupSetpointDetails();
  const dialog = card._renderHelpDialog('overview', 'Overview');
  assert.match(dialog, /role="dialog" aria-modal="true" aria-label=Grid Setpoint/);
  assert.match(dialog, /\+50 W/);
  assert.ok(dialog.includes(`−${(2000).toLocaleString()} W`));
  assert.doesNotMatch(dialog, /Mode and permissions/);
  card._closeHelp();
  assert.doesNotMatch(card.render(), /calculation-terms/);
  assert.deepEqual(calls, []);
});

test('Overview and the open Grid Setpoint dialog read signed HA targets in watts without scaling calculation terms', () => {
  const { card, states, prefix } = setupSetpointDetails();
  const cap = (5000).toLocaleString();
  const request = (6000).toLocaleString();
  for (const [unit, positive, negative] of [
    ['W', '5000', '-5000'], ['kW', '5', '-5'], ['mW', '5000000', '-5000000'],
    ['MW', '0.005', '-0.005'], ['GW', '0.000005', '-0.000005'], ['TW', '5e-9', '-5e-9'],
  ]) {
    for (const [state, setting, limit, expected, before] of [
      [positive, 6000, -1000, `${cap} W`, `${request} W`],
      [negative, -6000, 1000, `−${cap} W`, `−${request} W`],
      ['0', 0, 0, '0 W'],
      ['unavailable', 0, 0, '—'],
    ]) {
      card.hass = { ...card.hass, states: {
        ...states, [`sensor.${prefix}_target_setpoint`]: { state, attributes: {
          unit_of_measurement: unit, calculation: {
            setting_w: setting, pv_charge_w: 0, surplus_w: 0, grid_consumer_w: 0, limits_w: limit,
          },
        } },
      } };
      const rendered = card.render();
      const targets = [...rendered.matchAll(/class="setpoint-result"[^>]*>\s*<strong>([^<]+)<\/strong>/g)].map(match => match[1]);
      assert.deepEqual(targets, [expected, before ? `${expected} (${before})` : expected], `${state} ${unit}`);
      assert.equal(rendered.includes('Calculation unavailable'), state === 'unavailable');
    }
  }
});

test('Overview displays a capped target and preserves zero and unavailable calculation states', () => {
  const { card, states, prefix } = setupSetpointDetails();
  const sensor = states[`sensor.${prefix}_target_setpoint`];
  sensor.state = '-400';
  sensor.attributes.calculation.limits_w = 50;
  assert.match(card._renderOverviewView(), /<strong>−400 W<\/strong>/);
  assert.match(card.render(), /<strong>−400 W \(−450 W\)<\/strong>/);
  const consumerId = `switch.${prefix}_grid_consumer`;
  for (const consumer of [
    undefined,
    { state: 'on', attributes: {} },
    { state: 'on', attributes: { source_entity: null } },
    ...['off', 'unknown', 'unavailable'].map(state => ({ state, attributes: { source_entity: 'sensor.ev_power' } })),
  ]) {
    states[consumerId] = consumer;
    const rendered = card.render();
    assert.doesNotMatch(rendered, /<dt>Grid consumer<\/dt>/);
    assert.match(rendered, /<strong>−400 W \(−450 W\)<\/strong>/);
  }
  states[consumerId] = { state: 'on', attributes: { source_entity: 'sensor.ev_power' } };
  assert.match(card.render(), /<dt>Grid consumer<\/dt>/);
  sensor.state = '0';
  Object.keys(sensor.attributes.calculation).forEach(key => { sensor.attributes.calculation[key] = 0; });
  assert.match(card.render(), /<strong>0 W<\/strong>/);
  assert.match(card.render(), /<dt>Grid consumer<\/dt>/);
  sensor.state = 'unavailable';
  assert.doesNotMatch(card._renderOverviewView(), /Calculation unavailable|calculation-terms/);
  assert.match(card.render(), /Calculation unavailable/);
  assert.match(card.render(), /<strong>—<\/strong>/);
  delete states[`sensor.${prefix}_target_setpoint`];
  assert.match(card.render(), /Calculation unavailable/);
});

test('Overview help works and editor selection emits the existing config-changed event', () => {
  const { card, editor, templates } = setup();
  card._helpOpen = true;
  assert.match(card.render(), /Help – Overview/);
  assert.match(card.render(), /Grid setpoint calculation/);
  editor.setConfig({ type: 'custom:victron-charge-controller-card', view: 'overview', entity_prefix: 'garage' });
  assert.match(editor.render(), /value="overview" \?selected=true/);
  const select = templates.find(node => node.strings.join('').includes('<select id="view"'));
  binding(select, '@change')({ target: { value: 'overview' } });
  assert.equal(editor.lastEvent.type, 'config-changed');
  assert.equal(editor.lastEvent.detail.config.view, 'overview');
  assert.equal(editor.lastEvent.detail.config.entity_prefix, 'garage');
});

function openCardHelp(view, label) {
  const { card, templates, browser } = setup();
  card.setConfig({ ...card.config, view });
  browser.addEventListener = () => {};
  card.updateComplete = Promise.resolve();
  card.render();
  const selector = label ? `aria-label=Help for ${label}` : 'aria-label="Show help"';
  const button = templates.find(node => node.rendered.includes(selector));
  assert.ok(button, selector);
  binding(button, '@click')({ currentTarget: {} });
  return card.render();
}

test('Mode, Charge Allowed and Plan help explain when SOC Recovery overrides a slot', () => {
  for (const [view, label] of [['overview', 'Mode'], ['settings', 'Charge Allowed'], ['plan']]) {
    const help = openCardHelp(view, label);
    assert.match(help, /SOC Recovery.*Auto.*Manual.*Charge Allowed.*outside a Charge slot.*Discharge/i);
    assert.match(help, /GX minimum.*20%.*18%.*21%.*Max SOC/);
    assert.doesNotMatch(help, /grid charging requires a scheduled Charge period|Outside those times, it uses Idle/);
  }
});

test('Replan Hours help identifies the local default, Manual reset and how to disable it', () => {
  for (const [view, label] of [['settings'], ['settings', 'Recalculation Hours'], ['overview', 'Mode']]) {
    const help = openCardHelp(view, label);
    assert.match(help, /Replan Hours.*Recalculation Hours.*18:00.*Home Assistant/);
    assert.match(help, /Manual.*clear.*Charge and Discharge.*unexpired manual PV Charge.*active fixed plan/);
    assert.match(help, /remove all hours.*timed/i);
  }
});

test('Plan help and the active template distinguish applied hours from per-date edits', () => {
  const { card, templates, states, prefix } = setup();
  states[`sensor.${prefix}_fixed_plans`] = {
    state: '1', attributes: { active: 1, plans: { 1: { charge_hours: [4] } } },
  };
  card.setConfig({ ...card.config, view: 'plan' });
  card.render();
  binding(templates.find(node => node.rendered.includes('title=Fixed plan 1')), '@click')();
  const editor = card.render();
  assert.match(editor, /Deactivate plan/);
  const help = openCardHelp('plan');
  for (const text of [editor, help]) {
    assert.match(text, /applied hours.*until.*reappl/i);
  }
  assert.match(help, /one date.*immediate/i);
  assert.match(help, /Auto.*Recalculate.*available prices/);
  assert.match(help, /Manual.*deactivate.*reactivate/i);
  assert.match(help, /deactivat.*Auto.*recalculat/i);
  assert.match(help, /blocks.*Auto.*explicit.*fixed plan.*Force/i);
});

test('Settings and History help refer to the current import and export formulas', () => {
  for (const view of ['settings', 'history']) {
    const text = openCardHelp(view);
    assert.doesNotMatch(text, /Buy price|Sell price|\uFFFD/);
    assert.match(text, /Import price formula.*Export price formula.*sensor price/);
  }
});

test('Settings retains mode, permissions and tuning without Overview status; other views keep their routing', () => {
  const { card, calls } = setup();
  card.setConfig({ ...card.config, view: 'settings' });
  const settings = card.render();
  for (const label of ['Settings', 'Mode', 'Charge Allowed', 'Discharge Allowed', 'Battery Limits', 'Blocked Hours']) {
    assert.ok(settings.includes(label), label);
  }
  assert.doesNotMatch(settings, /setpoint-calculation|setpoint-result|status-row|10\.00 ct\/kWh/);
  for (const view of ['plan', 'history']) {
    card.setConfig({ ...card.config, view });
    card[view === 'plan' ? '_renderPlanView' : '_renderHistoryView'] = () => `${view}-content`;
    assert.ok(card.render().includes(`${view}-content`));
  }
  assert.equal(calls.length, 0);
});

for (const view of ['settings', 'overview']) for (const state of ['on', 'off', 'unknown', 'unavailable', null]) {
  test(`${view} Battery Power Control binds ${state} and targets the configured prefix`, () => {
    const { card, templates, calls, states, prefix } = setup();
    const entityId = `switch.${prefix}_battery_power_control`;
    states['sensor.battery'] = { state: '0' };
    if (state !== null) states[entityId] = { state, attributes: { source_entity: 'sensor.battery', feedback_status: 'active' } };
    card.setConfig({ ...card.config, view });
    card.render();
    const toggle = switches(templates).find(node => binding(node, 'aria-label') === 'Battery Power Control');
    assert.equal(binding(toggle, '.checked'), state === 'on');
    assert.equal(binding(toggle, '.disabled'), !['on', 'off'].includes(state));
    changeSwitch(toggle);
    assert.deepEqual(JSON.parse(JSON.stringify(calls)), ['on', 'off'].includes(state) ? [[
      'switch', state === 'on' ? 'turn_off' : 'turn_on', { entity_id: entityId },
    ]] : []);
  });
}

test('Overview and Plan show Price unavailable for a missing sell rate without losing a valid buy rate', () => {
  const { card, states, prefix } = relativeSetup();
  const sensor = states[`sensor.${prefix}_current_price`];
  sensor.attributes = { import_price_eur_per_kwh: 0.12, export_price_eur_per_kwh: null };
  for (const view of ['overview', 'plan']) {
    card.setConfig({ ...card.config, view });
    assert.ok(card.render().includes('Buy 12.00 ct/kWh · Sell Price unavailable'), view);
  }
  sensor.attributes.export_price_eur_per_kwh = 0;
  assert.ok(card.render().includes('Buy 12.00 ct/kWh · Sell 0.00 ct/kWh'));
  sensor.state = 'unavailable';
  const outage = card.render();
  assert.ok(outage.includes('Price unavailable'));
  assert.ok(!outage.includes('Buy 12.00 ct/kWh'));
});

test('Overview uses the GX battery input without an HA power mirror and keeps Off available during an outage', () => {
  const { card, templates, calls, states, prefix } = setup();
  const entityId = `switch.${prefix}_battery_power_control`;
  const attributes = { source_type: 'gx', source_configured: true, source_available: true, power_w: 400 };
  states[entityId] = { state: 'off', attributes };
  const toggle = () => switches(templates).find(node => binding(node, 'aria-label') === 'Battery Power Control');
  card.render();
  assert.equal(binding(toggle(), '.disabled'), false);
  assert.doesNotMatch(toggle().rendered, /GX battery ·|power-source/);
  changeSwitch(toggle());

  states[entityId] = { state: 'on', attributes: {
    ...attributes, source_available: false, power_w: null, feedback_status: 'fallback',
  } };
  templates.length = 0;
  card.render();
  assert.doesNotMatch(toggle().rendered, /GX battery ·|power-source/);
  assert.equal(binding(toggle(), '.disabled'), false);
  changeSwitch(toggle());
  assert.deepEqual(plain(calls), [
    ['switch', 'turn_on', { entity_id: entityId }],
    ['switch', 'turn_off', { entity_id: entityId }],
  ]);
});

test('Battery Power Control explains missing configuration and permits off during sensor outage', () => {
  const { card, templates, calls, states, prefix } = setup();
  const entityId = `switch.${prefix}_battery_power_control`;
  states[entityId] = { state: 'off', attributes: { source_entity: null } };
  assert.match(card.render(), /GX battery power is unavailable/);
  const disabled = switches(templates).find(node => binding(node, 'aria-label') === 'Battery Power Control');
  assert.equal(binding(disabled, '.disabled'), true);
  changeSwitch(disabled);
  assert.equal(calls.length, 0);
  states[entityId] = { state: 'on', attributes: { source_entity: 'sensor.battery', power_w: null, feedback_status: 'fallback' } };
  states['sensor.battery'] = { state: 'unavailable', attributes: {} };
  templates.length = 0;
  assert.match(card._renderBatteryPowerControl(), /title=Battery power is invalid, unavailable or stale/);
  const enabled = switches(templates).find(node => binding(node, 'aria-label') === 'Battery Power Control');
  assert.equal(binding(enabled, '.disabled'), false);
  changeSwitch(enabled);
  assert.equal(calls[0][1], 'turn_off');
  states[entityId].state = 'unavailable';
  changeSwitch(enabled);
  assert.equal(calls.length, 1);
});

for (const [status, message] of [
  ['waiting', 'Waiting for a baseline or settled battery reading before the next feedback adjustment.'],
  ['fallback', 'grid-only control is active with the existing offsets'],
  ['inactive', 'Battery feedback is inactive for the current action'],
  ['active', 'Battery feedback is active; Charge / Discharge Power targets battery watts.'],
]) test(`Battery Power Control keeps ${status} in its tooltip without hint text`, () => {
  const { card, templates, states, prefix } = setup();
  states[`switch.${prefix}_battery_power_control`] = { state: 'on', attributes: {
    source_entity: 'sensor.battery', feedback_status: status,
  } };
  states[`number.${prefix}_charge_power`] = { state: '3000', attributes: {} };
  const rendered = card._renderControlsView();
  assert.ok(rendered.includes(message));
  const toggle = switches(templates).find(node => binding(node, 'aria-label') === 'Battery Power Control');
  assert.ok(binding(toggle, 'title').includes(message));
  assert.doesNotMatch(card._renderBatteryPowerControl(), /forecast-status|role="status"/);
  assert.ok(rendered.indexOf('aria-label=Battery Power Control') < rendered.indexOf('Help for Charge Power'));
  states[`switch.${prefix}_battery_power_control`].state = 'off';
  assert.ok(!card._renderBatteryPowerControl().includes(message));
});

for (const [status, message] of [
  ['waiting', 'Waiting for settled grid and battery reports'],
  ['active', 'Measured grid and battery power'],
  ['fallback', 'Grid and battery reports cannot be paired'],
]) test(`Battery Power Control explains ${status} paired feedback`, () => {
  const { card, states, prefix } = setup();
  states[`switch.${prefix}_battery_power_control`] = { state: 'on', attributes: {
    source_entity: 'sensor.battery', feedback_status: status, feedback_source: 'grid_and_battery',
  } };
  assert.ok(card._renderBatteryPowerControl().includes(message));
});

for (const [limitStatus, message] of [
  ['active', 'The grid meter continues to limit charging.'],
  ['limited', 'The grid meter continues to limit charging.'],
  ['battery_contribution_unknown', 'The grid meter continues to limit charging.'],
  ['import_limit_reached', 'Grid charging is paused at the import limit.'],
  ['grid_meter_unavailable', 'Grid charging is paused until the grid meter reports again.'],
  ['inactive', 'The controller uses the normal grid target.'],
  ['disabled', 'The controller uses the normal grid target.'],
]) test(`Paired fallback tooltip explains the ${limitStatus} import limit state`, () => {
  const { card, templates, states, prefix } = setup();
  states[`switch.${prefix}_battery_power_control`] = { state: 'on', attributes: {
    source_entity: 'sensor.battery', feedback_status: 'fallback', feedback_source: 'grid_and_battery',
  } };
  states[`switch.${prefix}_measured_grid_import_limit`] = {
    state: limitStatus === 'disabled' ? 'off' : 'on', attributes: { limit_status: limitStatus },
  };
  card.render();
  const toggle = switches(templates).find(node => binding(node, 'aria-label') === 'Battery Power Control');
  assert.ok(binding(toggle, 'title').includes(message), binding(toggle, 'title'));
});

for (const sign of [1, -1]) test(`Overview includes signed battery feedback and clamps (${sign})`, () => {
  const { card, states, prefix } = setupSetpointDetails();
  const sensor = states[`sensor.${prefix}_target_setpoint`];
  sensor.attributes.calculation = { setting_w: sign * 3000, battery_feedback_w: sign * 1000,
    pv_charge_w: 0, surplus_w: 0, grid_consumer_w: 0, limits_w: sign * -500 };
  sensor.state = String(sign * 3500);
  const rendered = card.render();
  assert.match(rendered, /<dt>Battery feedback<\/dt>/);
  assert.ok(rendered.includes(`${sign > 0 ? '+' : '−'}${(1000).toLocaleString()} W`));
  assert.ok(rendered.includes(`<strong>${sign > 0 ? '' : '−'}${(3500).toLocaleString()} W (${sign > 0 ? '' : '−'}${(4000).toLocaleString()} W)</strong>`));
});

test('Grid Setpoint identifies the grid input for each battery feedback source', () => {
  const { card, states, prefix } = setupSetpointDetails();
  states[`sensor.${prefix}_target_setpoint`] = { state: '5000', attributes: { calculation: {
    setting_w: 3000, battery_feedback_w: 3000, pv_charge_w: 0, surplus_w: 0, grid_consumer_w: 0, limits_w: -1000,
  } } };
  for (const [source, detail] of [
    ['grid_and_battery', 'Measured grid − battery'],
    ['battery_only', 'Applied grid baseline − battery'],
    [null, 'Grid source unavailable'],
  ]) {
    states[`switch.${prefix}_battery_power_control`] = { state: 'on', attributes: { feedback_source: source } };
    const feedback = card.render().match(/<dt>Battery feedback<\/dt>\s*<dd>[^<]+<\/dd>\s*<dd class="calculation-detail">([^<]+)/);
    assert.equal(feedback?.[1], detail, source);
  }
});

test('Overview hides zero or absent battery feedback and preserves consumer terms', () => {
  const { card, states, prefix } = setupSetpointDetails();
  const calculation = states[`sensor.${prefix}_target_setpoint`].attributes.calculation;
  for (const present of [false, true]) {
    if (present) calculation.battery_feedback_w = 0;
    const rendered = card.render();
    assert.doesNotMatch(rendered, /Calculation unavailable|<dt>Battery feedback<\/dt>/);
    assert.match(rendered, /<dt>Grid consumer<\/dt>/);
    assert.match(rendered, /<strong>−450 W<\/strong>/);
  }
});

for (const value of [NaN, Infinity, -Infinity, null, undefined, '1000']) {
  test(`Overview rejects explicitly invalid battery feedback ${String(value)}`, () => {
    const { card, states, prefix } = setupSetpointDetails();
    states[`sensor.${prefix}_target_setpoint`].attributes.calculation.battery_feedback_w = value;
    assert.match(card.render(), /Calculation unavailable/);
  });
}

test('Battery Power Control help explains configuration, sampling, coexistence and limits', () => {
  const { card, templates } = setup();
  card._renderBatteryPowerControl();
  const label = templates.find(node => node.rendered.includes('aria-label=Help for Battery Power Control'));
  card._openHelp = topic => { card._helpOpen = true; card._helpTopic = topic; };
  binding(label, '@click')({ currentTarget: {} });
  const rendered = card._renderHelpDialog('settings', 'Settings');
  for (const text of ['directly from the GX', 'positive when charging', 'negative when discharging', 'starts off',
    'keeps your choice after a restart', 'report timestamps must be at most 12 seconds apart', 'PV Charge',
    'solar-only discharge', 'each new reading once', '5 seconds after changing the grid target before adjusting again',
    '120 seconds', 'solar surplus and Grid Consumer adjustments',
    'Battery level limits', 'battery may not reach the requested power', 'new target 4000 W']) {
    assert.ok(rendered.includes(text), text);
  }
});

function relativeSetup(relative = 'on', mode = 'auto') {
  const result = setup({ mode });
  const { card, states, prefix } = result;
  card.setConfig({ ...card.config, view: 'settings' });
  if (relative !== null) states[`switch.${prefix}_relative_auto_mode`] = { state: relative, attributes: {} };
  for (const [key, value] of Object.entries({
    cheapest_hours_auto_charge: '0', expensive_hours_auto_discharge: '1.25',
    charge_price_threshold: '4', discharge_price_threshold: '6',
  })) states[`number.${prefix}_${key}`] = { state: value, attributes: key.includes('hours')
    ? { min: 0, max: 12, step: .25 } : { min: -10, max: 30, step: .25 } };
  states[`sensor.${prefix}_charge_plan`] = { state: 'ready', attributes: {
    price_reference_min: -8.13, price_reference_max: 24.13,
    plan: [
      { date: '2035-01-01', hour: 12, price: -20, action: 'idle' },
      { date: '2035-01-02', hour: 12, price: 22, action: 'idle' },
    ],
  } };
  return result;
}
const ranges = templates => templates.filter(node => node.strings.join('').includes('<input type="range"'));
const thresholdLines = templates => templates.filter(node => node.strings.join('').includes('class="threshold-line-group"'));
const plain = value => JSON.parse(JSON.stringify(value));

for (const [state, gridSource, service] of [
  ['off', 'sensor.grid_power', 'turn_on'],
  ['on', 'sensor.grid_power', 'turn_off'],
  ['on', null, 'turn_off'],
  ['off', null, null],
  [null, null, null],
  ['unknown', 'sensor.grid_power', null],
  ['unavailable', 'sensor.grid_power', null],
]) {
  test(`Settings Measured Grid Import Limit handles ${state ?? 'missing'} with ${gridSource ?? 'no grid power sensor'}`, () => {
    const { card, templates, calls, states, prefix } = setup();
    const entityId = `switch.${prefix}_measured_grid_import_limit`;
    if (gridSource) states[gridSource] = { state: '-50' };
    if (state !== null) states[entityId] = { state, attributes: { grid_source_entity: gridSource } };
    states[`number.${prefix}_max_grid_setpoint`] = { state: '3000', attributes: {} };
    card.setConfig({ ...card.config, view: 'settings' });
    card.render();
    const toggles = templates.filter(node => node.strings.join('').includes('class="control-row toggle-row"')
      && node.rendered.includes('aria-label=Measured Grid Import Limit'));
    assert.equal(toggles.length, 1, 'one standalone Measured Grid Import Limit toggle');
    const [toggle] = toggles;
    const gridSettings = templates.find(node => node.rendered.includes('<span>Grid Settings</span>')
      && node.strings.join('').includes('class="section"'));
    assert.match(gridSettings.rendered, /aria-label=Max Grid Setpoint[\s\S]*aria-label=Measured Grid Import Limit/);
    assert.equal(binding(toggle, '.checked'), state === 'on');
    assert.equal(binding(toggle, '.disabled'), service === null);
    assert.deepEqual(calls, []);
    changeSwitch(toggle);
    assert.deepEqual(plain(calls), service ? [['switch', service, { entity_id: entityId }]] : []);
  });
}

test('Settings uses GX grid power without a mirror and keeps Off available after phase loss', () => {
  const { card, templates, calls, states, prefix } = setup();
  card.setConfig({ ...card.config, view: 'settings' });
  const entityId = `switch.${prefix}_measured_grid_import_limit`;
  const attributes = { grid_source_type: 'gx', grid_source_configured: true, grid_source_available: true, grid_power_w: 600 };
  states[entityId] = { state: 'off', attributes };
  const toggle = () => templates.find(node => node.rendered.includes('aria-label=Measured Grid Import Limit'));
  card.render();
  assert.equal(binding(toggle(), '.disabled'), false);
  assert.doesNotMatch(toggle().rendered, /GX grid ·|power-source/);
  changeSwitch(toggle());

  states[entityId] = { state: 'on', attributes: {
    ...attributes, grid_source_available: false, grid_power_w: null, limit_status: 'grid_meter_unavailable',
  } };
  templates.length = 0;
  card.render();
  assert.doesNotMatch(toggle().rendered, /GX grid ·|power-source/);
  assert.equal(binding(toggle(), '.disabled'), false);
  changeSwitch(toggle());
  assert.deepEqual(plain(calls), [
    ['switch', 'turn_on', { entity_id: entityId }],
    ['switch', 'turn_off', { entity_id: entityId }],
  ]);
});

test('Settings preserves legacy external references without inventing their availability', () => {
  const { card, states, prefix } = setup();
  card.setConfig({ ...card.config, view: 'settings' });
  states[`switch.${prefix}_measured_grid_import_limit`] = {
    state: 'off', attributes: { grid_source_entity: 'sensor.external' },
  };
  const rendered = card.render();
  assert.ok(rendered.includes('title=sensor.external'));
  assert.ok(rendered.includes('title=sensor.ev_power'));
  assert.equal(card._powerSource('measured_grid_import_limit').disabled, true);
  states['sensor.external'] = { state: 'unavailable' };
  assert.equal(card._powerSource('measured_grid_import_limit').disabled, true);
  states['sensor.external'] = { state: '0' };
  assert.equal(card._powerSource('measured_grid_import_limit').disabled, false);
});

test('Settings keeps the external grid and consumer sensor IDs in tooltips through an outage', () => {
  const { card, calls, states, templates, prefix } = setup();
  card.setConfig({ ...card.config, view: 'settings' });
  const limit = `switch.${prefix}_measured_grid_import_limit`;
  const consumer = `switch.${prefix}_grid_consumer`;
  states[limit] = { state: 'on', attributes: {
    grid_source_type: 'ha', grid_source_entity: 'sensor.external', grid_source_configured: true,
    grid_source_available: true, grid_power_w: -200,
  } };
  states[consumer] = { state: 'on', attributes: {
    source_type: 'ha', source_entity: 'sensor.load', source_configured: true, source_available: true, power_w: 50,
  } };
  const ready = card.render();
  assert.ok(ready.includes('title=sensor.external'));
  assert.ok(ready.includes('title=sensor.load'));
  card._openHelp = topic => { card._helpOpen = true; card._helpTopic = topic; };
  for (const [label, source] of [['Measured Grid Import Limit', 'sensor.external'], ['Grid Consumer', 'sensor.load']]) {
    const button = templates.find(node => node.rendered.includes(`aria-label=Help for ${label}`));
    binding(button, '@click')({ currentTarget: {} });
    assert.ok(card._renderHelpDialog('settings', 'Settings').includes(source));
  }
  card._helpOpen = false;
  Object.assign(states[limit].attributes, { grid_source_available: false, grid_power_w: null });
  Object.assign(states[consumer].attributes, { source_available: false, power_w: null });
  templates.length = 0;
  const outage = card.render();
  assert.ok(outage.includes('title=sensor.external'));
  assert.ok(outage.includes('title=sensor.load'));
  assert.doesNotMatch(outage, /power-source|Consumer power is invalid|zero offset is applied/);
  for (const label of ['Measured Grid Import Limit', 'Grid Consumer']) {
    const toggle = templates.find(node => node.rendered.includes(`aria-label=${label}`));
    changeSwitch(toggle);
  }
  assert.deepEqual(plain(calls), [
    ['switch', 'turn_off', { entity_id: limit }],
    ['switch', 'turn_off', { entity_id: consumer }],
  ]);
});

for (const [label, key, prefix] of [
  ['Battery Power Control', 'battery_power_control', ''],
  ['Grid Consumer', 'grid_consumer', ''],
  ['Measured Grid Import Limit', 'measured_grid_import_limit', 'grid_'],
]) test(`${label} rechecks its reading before enabling and allows Off during an outage`, () => {
  const { card, calls, states, templates, prefix: device } = setup();
  card.setConfig({ ...card.config, view: 'settings' });
  const entity_id = `switch.${device}_${key}`;
  const attributes = { [prefix + 'source_configured']: true, [prefix + 'source_available']: true, [prefix + 'power_w']: 0 };
  const state = states[entity_id] = { state: 'off', attributes };
  const render = () => {
    templates.length = 0;
    card.render();
    return templates.find(node => node.rendered.includes(`aria-label=${label}`)
      && node.strings.some(part => part.endsWith('.disabled=')));
  };
  const ready = render();
  assert.equal(binding(ready, '.disabled'), false);
  attributes[prefix + 'source_available'] = false;
  attributes[prefix + 'power_w'] = null;
  assert.equal(changeSwitch(ready).checked, false, 'a lost reading restores the switch');
  const unavailable = render();
  assert.equal(binding(unavailable, '.disabled'), true);
  changeSwitch(unavailable);
  assert.deepEqual(calls, []);
  state.state = 'on';
  const enabled = render();
  assert.equal(binding(enabled, '.disabled'), false);
  changeSwitch(enabled);
  assert.deepEqual(plain(calls), [['switch', 'turn_off', { entity_id }]]);
  state.state = 'off';
  attributes[prefix + 'source_available'] = true;
  attributes[prefix + 'power_w'] = 0;
  changeSwitch(render());
  assert.equal(calls[1][1], 'turn_on');
});

test('Settings Measured Grid Import Limit help opens while the toggle is disabled', () => {
  const { card, templates, states, prefix } = setup();
  states[`switch.${prefix}_measured_grid_import_limit`] = { state: 'off', attributes: {} };
  card.setConfig({ ...card.config, view: 'settings' });
  card.render();
  const label = templates.find(node => node.rendered.includes('aria-label=Help for Measured Grid Import Limit'));
  assert.ok(label);
  assert.match(label.rendered, /<button type="button"[^>]*aria-haspopup="dialog"/);
  card._openHelp = topic => { card._helpOpen = true; card._helpTopic = topic; };
  binding(label, '@click')({ currentTarget: {} });
  assert.equal(card._helpTopic.key, 'measured_grid_import_limit');
  const rendered = card._renderHelpDialog('settings', 'Settings');
  assert.match(rendered, /role="dialog" aria-modal="true" aria-label=Measured Grid Import Limit/);
  assert.match(rendered, /GX meter/);
  assert.match(rendered, /external Home Assistant sensor/);
  assert.match(rendered, /Max Grid Setpoint/);
  assert.match(rendered, /Grid charging pauses/);
});

for (const mode of ['off', 'auto', 'manual', 'force_charge', 'force_discharge']) {
  test(`Relative Auto Mode binds the configured prefix and remains available in ${mode}`, () => {
    const { card, templates, calls, prefix } = relativeSetup('off', mode);
    const rendered = card.render();
    const toggle = templates.find(node => node.strings.join('').includes('class="control-row toggle-row relative-mode-toggle"'));
    assert.equal(binding(toggle, '.checked'), false);
    assert.equal(binding(toggle, '.disabled'), false);
    assert.match(toggle.rendered, /Absolute<\/button>[\s\S]*<ha-switch[\s\S]*>Relative<\/button>/);
    const row = templates.find(node => node.strings.join('').includes('class="auto-mode-toggles"'));
    assert.doesNotMatch(row.rendered, /Grid Consumer/);
    assert.ok(rendered.indexOf('Auto Mode') < rendered.indexOf('aria-label="Relative Auto Mode"'));
    changeSwitch(toggle);
    assert.deepEqual(plain(calls), [['switch', 'turn_on', { entity_id: `switch.${prefix}_relative_auto_mode` }]]);
  });
}

for (const state of [null, 'unknown', 'unavailable', 'off', 'on']) {
  test(`Relative Auto Mode ${state} safely controls labels and keeps durations available`, () => {
    const { card, states, templates, calls, prefix } = relativeSetup(state);
    const rendered = card.render();
    const toggle = templates.find(node => node.strings.join('').includes('class="control-row toggle-row relative-mode-toggle"'));
    assert.equal(binding(toggle, '.checked'), state === 'on');
    assert.equal(binding(toggle, '.disabled'), !['on', 'off'].includes(state));
    const controls = ranges(templates);
    for (const [label, value] of [['Charge Duration', '0'], ['Discharge Duration', '1.25']]) {
      const control = controls.find(node => binding(node, 'aria-label') === label);
      assert.equal(binding(control, '.disabled'), false);
      assert.equal(binding(control, '.value'), value);
    }
    for (const type of ['Charge', 'Discharge']) {
      assert.ok(controls.some(node => binding(node, 'aria-label') === `${type} Price ${state === 'on' ? 'Delta' : 'Threshold'}`));
    }
    assert.doesNotMatch(rendered, /Duration budgets are ignored.*Saved duration values are retained/);
    if (!['on', 'off'].includes(state)) {
      assert.match(rendered, /switch is unavailable; absolute price settings are shown/);
      assert.equal(binding(toggle, 'role'), 'group');
      assert.match(binding(toggle, 'aria-label'), /Relative Auto Mode switch is unavailable/);
      changeSwitch(toggle);
      assert.equal(calls.length, 0);
    } else {
      states[`switch.${prefix}_relative_auto_mode`].state = 'unavailable';
      changeSwitch(toggle);
      assert.equal(calls.length, 0, 'handler rechecks current switch availability');
    }
  });
}

test('Unavailable numeric settings have no invented value or active slider', () => {
  const { card, states, templates, prefix } = relativeSetup('off');
  for (const state of ['unavailable', 'unknown', '', 'NaN', 'Infinity']) {
    states[`number.${prefix}_charge_power`] = { state, attributes: { min: 0, max: 5000 } };
    templates.length = 0;
    const rendered = card.render();
    const slider = ranges(templates).find(node => binding(node, 'aria-label') === 'Charge Power');
    assert.equal(binding(slider, '.disabled'), true);
    assert.match(slider.rendered, /class="slider-value">–</);
    assert.doesNotMatch(rendered, /NaN W|Infinity W/);
  }
});

for (const relative of ['on', 'off', null]) test(`duration sliders commit in Relative mode ${relative} and retain hold lock`, () => {
  const { card, states, templates, calls, prefix } = relativeSetup(relative);
  card.render();
  for (const [label, key, initial, next] of [
    ['Charge Duration', 'cheapest_hours_auto_charge', '0', '0.25'],
    ['Discharge Duration', 'expensive_hours_auto_discharge', '1.25', '2.5'],
  ]) {
    calls.length = 0;
    const control = ranges(templates).find(node => binding(node, 'aria-label') === label);
    const input = { disabled: false, value: initial };
    assert.equal(binding(control, '.disabled'), false);
    assert.equal(binding(control, 'min'), 0);
    assert.equal(binding(control, 'max'), 12);
    assert.equal(binding(control, 'step'), .25);
    const fire = (name, args = {}) => binding(control, '@' + name)({ target: input, ...args });
    fire('pointerdown', { pointerId: 1 });
    input.value = next;
    fire('input');
    assert.equal(input.value, initial, 'locked input reverts');
    fire('pointerup', { pointerId: 1 });
    assert.equal(calls.length, 0, 'locked input cannot commit');
    for (const key of ['Escape', 'Enter']) {
      fire('keydown', { key: 'ArrowRight' });
      input.value = next;
      fire('input');
      assert.equal(calls.length, 0, 'keyboard edits require confirmation');
      fire('keydown', { key, preventDefault() {} });
      if (key === 'Escape') assert.equal(input.value, initial);
    }
    assert.deepEqual(plain(calls), [['number', 'set_value', { entity_id: `number.${prefix}_${key}`, value: Number(next) }]]);
    states[`number.${prefix}_${key}`].state = next;
  }
  if (relative !== null) states[`switch.${prefix}_relative_auto_mode`].state = relative === 'on' ? 'off' : 'on';
  templates.length = 0;
  card.render();
  for (const [label, value] of [['Charge Duration', '0.25'], ['Discharge Duration', '2.5']]) {
    const control = ranges(templates).find(node => binding(node, 'aria-label') === label);
    assert.equal(binding(control, '.value'), value, 'entity value persists in either mode');
  }
});

for (const relative of ['off', 'on']) test(`every Settings help dialog has an example with Relative mode ${relative}`, () => {
  const { card, templates, calls, states, prefix } = relativeSetup(relative);
  states[`switch.${prefix}_grid_feed_in_control`] = { state: 'on', attributes: {} };
  for (const key of ['charge_power', 'discharge_power', 'pv_charging_battery_share',
    'min_soc', 'max_soc', 'soc_hysteresis', 'idle_setpoint', 'min_grid_setpoint', 'max_grid_setpoint',
    'grid_feed_in_price_threshold', 'default_max_grid_feed_in', 'reduced_max_grid_feed_in']) {
    states[`number.${prefix}_${key}`] = { state: '1', attributes: { min: 0, max: 100, step: 1 } };
  }
  card.render();
  const helpButtons = templates.filter(node => /setting-help-label|setting-help-icon/.test(node.strings.join('')));
  const topics = new Set();
  card._openHelp = topic => { card._helpOpen = true; card._helpTopic = topic; };
  for (const button of helpButtons) {
    binding(button, '@click')({ currentTarget: {} });
    const { key } = card._helpTopic;
    topics.add(key);
    const rendered = card._renderHelpDialog('settings', 'Settings');
    assert.match(rendered, /(?:Example:|For example,)/, key);
    if (key === 'price_formulas') {
      assert.match(binding(button, 'title'), /Import and Export price formulas.*effective prices/);
      assert.match(rendered, /\(price \+ 10\) \* 1\.21/);
    }
    if (key === 'grid_feed_in_control' || key === 'control_dc_coupled_feed_in') {
      assert.match(rendered, /Price unavailable/);
      assert.match(rendered, /last confirmed/);
    }
    if (key === 'grid_feed_in_control' || key === 'default_max_grid_feed_in') {
      assert.match(rendered, /turning (?:this switch|Feed-in Control) off.*0 W.*GX/i);
      assert.match(rendered, /Overview.*GX status.*Observed.*Maximum feed-in/);
      assert.doesNotMatch(rendered, /limit restored when you turn Feed-in Control off/);
    }
    if (key === 'control_mode' || key === 'schedule_actions') {
      assert.equal((rendered.match(/Example:/g) || []).length, key === 'control_mode' ? 5 : 2);
    }
  }
  assert.ok(topics.has('price_formulas'));
  assert.equal(topics.size, 32, 'all Settings help topics are reachable');
  card._helpTopic = null;
  assert.match(card._renderHelpDialog('settings', 'Settings'), /SOC means battery level/);
  assert.equal(calls.length, 0);
});

for (const relative of ['off', 'on']) test(`Absolute and Relative labels open their own help with Relative mode ${relative}`, () => {
  const { card, templates, calls } = relativeSetup(relative);
  card.render();
  card._openHelp = topic => { card._helpOpen = true; card._helpTopic = topic; };
  for (const name of ['Absolute', 'Relative']) {
    const label = templates.find(node => node.rendered.includes(`aria-label=Help for ${name}`));
    assert.match(label.rendered, /aria-haspopup="dialog"/);
    binding(label, '@click')({ currentTarget: {} });
    assert.equal(card._helpTopic.key, `${name.toLowerCase()}_auto_mode`);
    const rendered = card._renderHelpDialog('settings', 'Settings');
    assert.ok(rendered.includes(`role="dialog" aria-modal="true" aria-label=${name}`));
    if (name === 'Absolute') {
      assert.match(rendered, /up to 2 hours.*10 ct\/kWh or less/);
      assert.match(rendered, /duration of 0 h selects no periods/);
      assert.match(rendered, /discharge wins/);
      assert.doesNotMatch(rendered, /30 − 10 = 20|Duration limits do not apply/);
    } else {
      assert.match(rendered, /30 − 10 = 20/);
      assert.match(rendered, /up to their separate durations/);
      assert.match(rendered, /charging wins/);
      assert.doesNotMatch(rendered, /up to 2 hours/);
    }
  }
  assert.equal(calls.length, 0);
});

test('relative help follows the active mode, retains numeric ranges, and explains schedule timing', () => {
  const { card, states, prefix } = relativeSetup();
  card._helpOpen = true;
  card._helpTopic = { key: 'charge_price_threshold', label: 'Charge Price Threshold', unit: ' ct/kWh' };
  let rendered = card._renderHelpDialog('settings', 'Settings');
  for (const text of ['aria-label=Charge Price Delta', 'price difference', 'negative delta', 'exactly at that result are included',
    '30 − 10 = 20', 'before blocked hours and PV Charge', 'Charging wins', 'Charge Duration; 0 h selects none',
    'Minimum', '-10 ct/kWh', '30 ct/kWh', '0.25 ct/kWh']) assert.ok(rendered.includes(text), text);
  card._helpTopic = { key: 'discharge_price_threshold', label: 'Discharge Price Delta' };
  assert.match(card._renderHelpDialog('settings', 'Settings'), /5 \+ 10 = 15/);
  card._helpTopic = { key: 'cheapest_hours_auto_charge', label: 'Charge Duration' };
  assert.match(card._renderHelpDialog('settings', 'Settings'), /limits the total grid charging time[\s\S]*0 h selects no automatic grid charging[\s\S]*same saved duration applies in Absolute mode/);
  card._helpTopic = { key: 'relative_auto_mode', label: 'Relative Auto Mode' };
  rendered = card._renderHelpDialog('settings', 'Settings');
  for (const text of ['switch to the right', 'zero or negative', 'tomorrow or later', 'charging wins',
    'Permission switches', 'battery level limits', 'any mode', 'only rebuilds the schedule in Auto',
    'saved mode and schedule return without rebuilding', 'chart lines without changing the plan']) assert.ok(rendered.includes(text), text);
  for (const key of ['control_mode', 'schedule_actions']) {
    card._helpTopic = { key, label: key };
    assert.match(card._renderHelpDialog('settings', 'Settings'), /Relative mode uses price differences[\s\S]*Both use Charge and Discharge Durations/);
  }
  card._helpTopic = null;
  assert.match(card._renderHelpDialog('plan', 'Plan'), /Lines reflect current selection cutoffs/);
  states[`switch.${prefix}_relative_auto_mode`].state = 'off';
  card._helpTopic = { key: 'charge_price_threshold', label: 'Charge Price Delta', unit: ' ct/kWh' };
  rendered = card._renderHelpDialog('settings', 'Settings');
  assert.match(rendered, /aria-label=Charge Price Threshold/);
  assert.match(rendered, /up to Charge Duration/);
  assert.doesNotMatch(rendered, /price difference/);
});

function chartCutoffs(result) {
  const { card, templates } = result;
  templates.length = 0;
  card._renderAutoPlanContent();
  return thresholdLines(templates).map(node => {
    const label = node.rendered.match(/class="plan-threshold-label"[^>]*>([^<]+)</);
    return [node.strings.join('').includes('data-type="charge"') ? 'charge' : 'discharge', Number(label[1])];
  });
}

test('both days use global backend references, with delta pending values reconciled against number entities', () => {
  const result = relativeSetup(), { card, states, prefix } = result;
  assert.deepEqual(chartCutoffs(result), [['charge', 20.1], ['discharge', -2.1], ['charge', 20.1], ['discharge', -2.1]]);
  // Neither displayed day's extrema (-20 and 22) equals the backend's full selection horizon.
  card._pendingThresholds = { charge: { value: 5.25 }, discharge: { value: -1.5 } };
  assert.deepEqual(chartCutoffs(result), [['charge', 18.9], ['discharge', -9.6], ['charge', 18.9], ['discharge', -9.6]]);
  assert.equal(card._pendingThresholds.charge.value, 5.25);
  states[`number.${prefix}_charge_price_threshold`].state = '5.25';
  states[`number.${prefix}_discharge_price_threshold`].state = '-1.5';
  chartCutoffs(result);
  assert.deepEqual(plain(card._pendingThresholds), {});
  states[`sensor.${prefix}_charge_plan`].attributes.price_reference_max = 23.13;
  assert.equal(chartCutoffs(result)[0][1], 17.9, 'reference refresh changes the cutoff without a service or replan');
  assert.equal(result.calls.length, 0);
});

for (const missing of [null, undefined, NaN, Infinity, -Infinity, '24.13']) {
  test(`relative chart hides invalid references ${String(missing)} without substituting displayed prices`, () => {
    const result = relativeSetup(), attrs = result.states[`sensor.${result.prefix}_charge_plan`].attributes;
    attrs.price_reference_min = attrs.price_reference_max = missing;
    assert.deepEqual(chartCutoffs(result), []);
    assert.doesNotMatch(result.card._renderAutoPlanContent(), /Charge Cutoff|Discharge Cutoff/);
  });
}

test('zero references are valid and missing switch preserves absolute lines and clears pending units on mode changes', () => {
  const result = relativeSetup(null), { card, states, prefix } = result;
  assert.deepEqual(chartCutoffs(result), [['charge', 4], ['discharge', 6], ['charge', 4], ['discharge', 6]]);
  card._pendingThresholds = { charge: { value: 7 } };
  states[`switch.${prefix}_relative_auto_mode`] = { state: 'on', attributes: {} };
  chartCutoffs(result);
  assert.deepEqual(plain(card._pendingThresholds), {});
  states[`sensor.${prefix}_charge_plan`].attributes.price_reference_min = 0;
  states[`sensor.${prefix}_charge_plan`].attributes.price_reference_max = 0;
  states[`number.${prefix}_charge_price_threshold`].state = '-4';
  assert.deepEqual(chartCutoffs(result), [['charge', 4], ['discharge', 6], ['charge', 4], ['discharge', 6]]);
  card._pendingThresholds = { discharge: { value: 9 } };
  states[`switch.${prefix}_relative_auto_mode`].state = 'off';
  chartCutoffs(result);
  assert.deepEqual(plain(card._pendingThresholds), {});
});

function startThresholdDrag(result, type, timers) {
  const { card, templates } = result;
  card.classList = { add() {}, remove() {} };
  card._addThresholdDragListeners = () => {};
  card._removeThresholdDragListeners = () => {};
  card._clientToSvgY = value => value;
  templates.length = 0;
  card._renderAutoPlanContent();
  const line = thresholdLines(templates).find(node => node.strings.join('').includes(`data-type="${type}"`));
  assert.ok(line, `${type} line rendered`);
  const initialLabel = line.rendered.match(/<text[^>]*y="([^"]+)"[^>]*class="plan-threshold-label"[^>]*>([^<]+)</);
  const marker = { nodeType: 8, nodeValue: '?lit$marker$' };
  const text = { nodeType: 3, nodeValue: initialLabel[2] };
  const position = { y: initialLabel[1] };
  const label = { childNodes: [marker, text], lastChild: text, getAttribute: key => position[key],
    setAttribute: (key, value) => { position[key] = String(value); },
    set textContent(_) { assert.fail('must retain Lit markers'); } };
  const lines = [...line.rendered.matchAll(/<line[^>]*y1="([^"]+)"[^>]*y2="([^"]+)"/g)].map(([, y1, y2]) => ({
    attributes: { y1, y2 }, getAttribute(key) { return this.attributes[key]; },
    setAttribute(key, value) { this.attributes[key] = String(value); },
  }));
  assert.equal(lines.length, 2, 'both visible line and hit area are present');
  const original = { lines: lines.map(line => ({ ...line.attributes })), y: position.y, text: text.nodeValue };
  const assertRestored = () => {
    assert.deepEqual(lines.map(line => line.attributes), original.lines, 'restore both coordinates of both lines');
    assert.equal(position.y, original.y, 'restore label position');
    assert.equal(text.nodeValue, original.text, 'restore label text');
    assert.equal(label.childNodes[0], marker, 'preserve Lit comment marker');
    assert.equal(label.childNodes[1], text, 'preserve Lit text node');
  };
  const group = { classList: { add() {}, remove() {} }, closest: () => ({}), querySelectorAll: () => lines,
    querySelector: () => label, setPointerCapture() {}, hasPointerCapture: () => true,
    releasePointerCapture: pointer => { position.released = pointer; } };
  const event = { currentTarget: group, pointerId: 3, preventDefault() {}, stopPropagation() {} };
  binding(line, '@pointerdown')(event);
  timers.tick(1000);
  return { event, text, position, assertRestored, lines, original, move: price => {
    const { scaleMin, scaleRange, padT, plotH } = card._thresholdDrag.scale;
    card._onThresholdPointerMove({ ...event, clientY: padT + plotH - (price - scaleMin) / scaleRange * plotH });
  } };
}

function directionalThresholdSetup({ relative = 'on', type = 'charge', exportPrice = -20, current = 10, max = 100, step = .5 } = {}) {
  const result = relativeSetup(relative), { states, prefix } = result;
  const attrs = states[`sensor.${prefix}_charge_plan`].attributes;
  Object.assign(attrs, { price_formula_configured: true, price_reference_min: exportPrice, price_reference_max: 4 });
  for (const [index, entry] of attrs.plan.entries()) {
    Object.assign(entry, { price: exportPrice, import_price: index === 0 ? -10 : 4, export_price: exportPrice, action: 'discharge' });
  }
  const entityId = `number.${prefix}_${type}_price_threshold`;
  states[entityId] = { state: String(current), attributes: { min: -50, max, step } };
  return { ...result, entityId };
}

for (const { name, relative, type, exportPrice, current, max, step, target, expected } of [
  { name: 'moves a relative charge cutoff within a negative import range', relative: 'on', type: 'charge',
    exportPrice: -20, current: 10, max: 100, step: .5, target: -7, expected: 11 },
  { name: 'moves a relative discharge cutoff up a full step with flat negative prices', relative: 'on', type: 'discharge',
    exportPrice: -2, current: 2, max: 100, step: 1, target: 1, expected: 3 },
  { name: 'skips a relative charge write when a drag clamps to the current limit', relative: 'on', type: 'charge',
    exportPrice: -20, current: 10, max: 10, step: .5, target: -7 },
  { name: 'skips an absolute charge write when a drag clamps to the current limit', relative: 'off', type: 'charge',
    exportPrice: -20, current: 4, max: 4, step: .5, target: 5 },
]) {
  test(`directional threshold drag ${name}`, t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const result = directionalThresholdSetup({ relative, type, exportPrice, current, max, step });
    const { card, entityId, calls } = result;

    const drag = startThresholdDrag(result, type, t.mock.timers);
    drag.move(target);
    assert.equal(card._thresholdDrag.value, expected ?? current);
    card._onThresholdPointerUp(drag.event);
    assert.deepEqual(plain(calls), expected === undefined ? [] : [['number', 'set_value', { entity_id: entityId, value: expected }]]);
    assert.equal(card._pendingThresholds[type]?.value, expected);
    drag.assertRestored();
  });
}

for (const { type, target, step, current, expected, label } of [
  { type: 'charge', target: -1.2, step: 0.5, current: 5, expected: 5, label: '-0.9' },
  { type: 'discharge', target: 1, step: 0.5, current: 1.5, expected: 2, label: '0.7' },
  { type: 'charge', target: -1.2, step: 20, current: 5, expected: 5, label: '-0.9' },
]) {
  test(`directional ${type} drag stays within the plot at its ${target < 0 ? 'lower' : 'upper'} edge (step ${step})`, t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const result = directionalThresholdSetup({ type, current, step, exportPrice: -1.3 });
    const { card, calls, states, prefix, entityId } = result;
    const attrs = states[`sensor.${prefix}_charge_plan`].attributes;
    attrs.price_reference_max = 4.1;
    attrs.plan[0].import_price = -1.2;
    attrs.plan[1].import_price = 4.1;

    const drag = startThresholdDrag(result, type, t.mock.timers);
    drag.move(target);
    assert.equal(drag.text.nodeValue, label, 'preview stays on the plotted scale');
    card._onThresholdPointerUp(drag.event);
    assert.deepEqual(plain(calls), expected === current ? [] : [['number', 'set_value', { entity_id: entityId, value: expected }]]);
    assert.deepEqual(chartCutoffs(result).filter(([kind]) => kind === type), [[type, Number(label)], [type, Number(label)]]);
  });
}

for (const synchronous of [false, true]) {
  test(`directional threshold retries after a ${synchronous ? 'synchronous throw' : 'rejected service promise'}`, async t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const result = directionalThresholdSetup(), { card, states, entityId } = result;
    const submitted = [];
    card.hass.callService = (_domain, _service, { value }) => {
      submitted.push(value);
      if (submitted.length > 1) return Promise.resolve();
      const failure = new Error('Threshold write failed');
      if (synchronous) throw failure;
      return Promise.reject(failure);
    };
    const dragToNine = () => {
      const drag = startThresholdDrag(result, 'charge', t.mock.timers);
      drag.move(-5);
      card._onThresholdPointerUp(drag.event);
    };

    dragToNine();
    assert.equal(card._pendingThresholds.charge?.value, 9);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(card._pendingThresholds.charge, undefined);
    assert.match(messageText(card.render()), /Service call failed number\.set_value/);
    assert.deepEqual(chartCutoffs(result).filter(([type]) => type === 'charge'), [['charge', -6], ['charge', -6]]);

    dragToNine();
    assert.deepEqual(submitted, [9, 9]);
    states[entityId].state = '9';
    dragToNine();
    assert.equal(card._pendingThresholds.charge, undefined);
    assert.deepEqual(submitted, [9, 9], 'the confirmed threshold is a no-op');
  });
}

test('an older rejected threshold write leaves a newer optimistic edit of the same value intact', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const result = directionalThresholdSetup(), { card } = result;
  const attempts = [];
  card.hass.callService = (_domain, _service, { value }) => new Promise((resolve, reject) => {
    attempts.push({ value, resolve, reject });
  });
  for (const cutoff of [-5, -4, -5]) {
    const drag = startThresholdDrag(result, 'charge', t.mock.timers);
    drag.move(cutoff);
    card._onThresholdPointerUp(drag.event);
  }
  assert.deepEqual(attempts.map(({ value }) => value), [9, 8, 9]);
  const newest = card._pendingThresholds.charge;
  attempts[1].resolve();
  attempts[0].reject(new Error('First edit failed'));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(card._pendingThresholds.charge, newest);
  assert.equal(newest.value, 9);
  attempts[2].reject(new Error('Newest edit failed'));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(card._pendingThresholds.charge, undefined);
});

for (const [type, cutoff, delta, shown] of [
  ['charge', 20.02, 4, 20.13], ['charge', 24.5, -.25, 24.38], ['charge', -9, 30, -5.87], ['charge', 40, -10, 34.13],
  ['discharge', -3.02, 5, -3.13], ['discharge', -9.5, -1.25, -9.38], ['discharge', 24, 30, 21.87], ['discharge', -20, -10, -18.13],
]) {
  test(`relative ${type} drag at ${cutoff} snaps/clamps the signed delta ${delta} before deriving cutoff`, t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const result = relativeSetup(), { card, calls, prefix } = result;
    // Widen the displayed chart so drag targets can exceed the allowed delta range in both directions.
    result.states[`sensor.${prefix}_charge_plan`].attributes.plan[0].price = -20;
    result.states[`sensor.${prefix}_charge_plan`].attributes.plan[1].price = 40;
    const drag = startThresholdDrag(result, type, t.mock.timers);
    drag.move(cutoff);
    assert.equal(card._thresholdDrag.value, delta);
    assert.ok(Math.abs(card._thresholdDrag.price - shown) < 1e-8);
    assert.equal(drag.text.nodeValue, String(Math.round(shown * 10) / 10));
    card._onThresholdPointerUp(drag.event);
    assert.equal(card._thresholdDrag, null);
    assert.equal(drag.position.released, 3);
    assert.equal(card._pendingThresholds[type]?.value, delta, 'pending remains in delta units');
    assert.deepEqual(plain(calls), [['number', 'set_value', { entity_id: `number.${prefix}_${type}_price_threshold`, value: delta }]]);
    const displayed = chartCutoffs(result).filter(([kind]) => kind === type);
    assert.deepEqual(displayed, [[type, Math.round(shown * 10) / 10], [type, Math.round(shown * 10) / 10]]);
  });
}

for (const path of ['render', 'move', 'commit']) for (const change of ['mode', 'minimum', 'maximum', 'missing']) {
  test(`relative drag cancels on changed ${change} through ${path} without committing`, t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const result = relativeSetup(), { card, states, prefix, calls } = result;
    const drag = startThresholdDrag(result, 'charge', t.mock.timers);
    drag.move(10);
    assert.notDeepEqual(drag.lines.map(line => line.attributes), drag.original.lines);
    const attrs = states[`sensor.${prefix}_charge_plan`].attributes;
    if (change === 'mode') states[`switch.${prefix}_relative_auto_mode`].state = 'off';
    if (change === 'minimum') attrs.price_reference_min = -9;
    if (change === 'maximum') attrs.price_reference_max = 24.14;
    if (change === 'missing') attrs.price_reference_max = null;
    if (path === 'render') card.render();
    if (path === 'move') drag.move(21);
    if (path === 'commit') card._onThresholdPointerUp(drag.event);
    assert.equal(card._thresholdDrag, null);
    assert.equal(card._thresholdHoldTimer, null);
    assert.equal(drag.position.released, 3);
    drag.assertRestored();
    assert.equal(calls.length, 0);
    assert.deepEqual(plain(card._pendingThresholds), {});
  });
}

test('threshold pointer cancellation and missing references never commit or start a hold', t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const result = relativeSetup(), { card, states, prefix, calls } = result;
  const drag = startThresholdDrag(result, 'charge', t.mock.timers);
  drag.move(20);
  card._onThresholdPointerUp({ ...drag.event, type: 'pointercancel' });
  drag.assertRestored();
  card.render();
  drag.assertRestored();
  assert.equal(card._thresholdDrag, null);
  assert.equal(calls.length, 0);
  states[`sensor.${prefix}_charge_plan`].attributes.price_reference_max = null;
  card._onThresholdPointerDown(drag.event, 'charge', {});
  assert.equal(card._thresholdDrag, null);
  assert.equal(card._thresholdHoldTimer, null);
});

for (const state of ['unknown', 'unavailable']) {
  test(`relative lines ignore stale attributes on ${state} Charge Plan`, () => {
    const result = relativeSetup();
    result.states[`sensor.${result.prefix}_charge_plan`].state = state;
    assert.deepEqual(chartCutoffs(result), []);
  });
}

test('each relative cutoff requires its corresponding reference', () => {
  const result = relativeSetup(), attrs = result.states[`sensor.${result.prefix}_charge_plan`].attributes;
  attrs.price_reference_max = null;
  assert.deepEqual(chartCutoffs(result), [['discharge', -2.1], ['discharge', -2.1]]);
  attrs.price_reference_max = 24.13;
  attrs.price_reference_min = null;
  assert.deepEqual(chartCutoffs(result), [['charge', 20.1], ['charge', 20.1]]);
});

for (const type of ['charge', 'discharge']) {
  test(`absolute ${type} drag keeps absolute step snapping, service units and optimistic lines`, t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const result = relativeSetup('off'), { card, calls, prefix } = result;
    const drag = startThresholdDrag(result, type, t.mock.timers);
    drag.move(7.11);
    card._onThresholdPointerUp(drag.event);
    assert.equal(card._pendingThresholds[type]?.value, 7);
    assert.deepEqual(plain(calls), [['number', 'set_value', { entity_id: `number.${prefix}_${type}_price_threshold`, value: 7 }]]);
    assert.deepEqual(chartCutoffs(result).filter(([kind]) => kind === type), [[type, 7], [type, 7]]);
  });
}

test('absolute drag cannot commit after relative mode is enabled before rerender', t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const result = relativeSetup('off'), { card, states, prefix, calls } = result;
  const drag = startThresholdDrag(result, 'discharge', t.mock.timers);
  drag.move(7);
  states[`switch.${prefix}_relative_auto_mode`].state = 'on';
  card._onThresholdPointerUp(drag.event);
  drag.assertRestored();
  assert.equal(card._thresholdDrag, null);
  assert.equal(calls.length, 0);
  assert.deepEqual(plain(card._pendingThresholds), {});
});

for (const mode of ['on', 'off']) for (const type of ['charge', 'discharge']) for (const path of ['render', 'move', 'commit']) {
  test(`${type} threshold state change cancels through ${path} with relative mode ${mode}`, t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const result = relativeSetup(mode), { card, states, prefix, calls } = result;
    const drag = startThresholdDrag(result, type, t.mock.timers);
    drag.move(10);
    states[`number.${prefix}_${type}_price_threshold`].state = '5';
    if (path === 'render') card.render();
    if (path === 'move') drag.move(11);
    if (path === 'commit') card._onThresholdPointerUp(drag.event);
    assert.equal(card._thresholdDrag, null);
    assert.equal(card._thresholdHoldTimer, null);
    drag.assertRestored();
    assert.equal(calls.length, 0);
    assert.deepEqual(plain(card._pendingThresholds), {});
  });
}

for (const mode of ['on', 'off']) for (const type of ['charge', 'discharge']) {
  test(`explicit ${type} drag cancellation restores SVG coordinates and label with relative mode ${mode}`, t => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const result = relativeSetup(mode), { card, calls } = result;
    const drag = startThresholdDrag(result, type, t.mock.timers);
    drag.move(10);
    assert.notDeepEqual(drag.lines.map(line => line.attributes), drag.original.lines);
    card._finishThresholdDrag(false);
    drag.assertRestored();
    card.render();
    drag.assertRestored();
    assert.equal(calls.length, 0);
  });
}

test('configured power and idle ranges reach Settings sliders and their help after reload', () => {
  const { card, templates, states, prefix } = setup();
  card.setConfig({ ...card.config, view: 'settings' });
  states[`switch.${prefix}_grid_feed_in_control`] = { state: 'on', attributes: {} };
  const settings = [
    ['charge_power', 'Charge Power'], ['discharge_power', 'Discharge Power'],
    ['min_grid_setpoint', 'Min Grid Setpoint'], ['max_grid_setpoint', 'Max Grid Setpoint'],
    ['default_max_grid_feed_in', 'Default Max Feed-in'],
    ['reduced_max_grid_feed_in', 'Reduced Max Feed-in'], ['idle_setpoint', 'Idle Setpoint'],
  ];
  for (const [power, idle] of [[27000, 1700], [1201, 0]]) {
    for (const [key, label] of settings) {
      const min = key === 'idle_setpoint' ? -idle : key === 'min_grid_setpoint' ? -power : 0;
      const max = key === 'idle_setpoint' ? idle : key === 'min_grid_setpoint' ? 0 : power;
      const step = key === 'idle_setpoint' ? 10 : 100;
      states[`number.${prefix}_${key}`] = { state: '0', attributes: { min, max, step } };
      templates.length = 0;
      card.render();
      const slider = ranges(templates).find(node => binding(node, 'aria-label') === label);
      for (const [name, value] of Object.entries({ min, max, step })) assert.equal(binding(slider, name), value);
      card._helpOpen = true;
      card._helpTopic = { key, label, unit: ' W' };
      const help = card._renderHelpDialog('settings', 'Settings');
      for (const [name, value] of [['Minimum', min], ['Maximum', max], ['Step', step]]) {
        assert.ok(help.includes(`<dt>${name}</dt><dd>${value} W</dd>`), `${key} ${name}`);
      }
    }
  }
});

test('Overview separates Charge Power from the signed site load in a meter target', () => {
  const { card, states, prefix } = setupSetpointDetails();
  const sensor = states[`sensor.${prefix}_target_setpoint`];
  for (const [site, target] of [[1001, 4001], [-1001, 1999]]) {
    sensor.state = String(target);
    sensor.attributes.calculation = {
      setting_w: 3000, site_load_w: site, pv_charge_w: 0, surplus_w: 0,
      grid_consumer_w: 0, limits_w: 0,
    };
    const rendered = card.render();
    assert.ok(rendered.includes(`<strong>${target.toLocaleString()} W</strong>`));
    const settingRow = rendered.match(/<dt>Setting<\/dt>\s*<dd>([^<]+)<\/dd>\s*<dd class="calculation-detail">Mode power/);
    assert.equal(settingRow?.[1], `+${(3000).toLocaleString()} W`);
    const siteRow = rendered.match(/<dt>Site load<\/dt>\s*<dd>([^<]+)<\/dd>/);
    assert.equal(siteRow?.[1], `${site < 0 ? '−' : '+'}${(1001).toLocaleString()} W`);
  }
});

test('Overview explains held export and revised import targets when site load is uncertain', () => {
  const { card, states, prefix } = setupSetpointDetails();
  const sensor = states[`sensor.${prefix}_target_setpoint`];
  for (const [setting, adjustment] of [[2200, -4000], [2000, -1500]]) {
    const target = setting + adjustment;
    sensor.state = String(target);
    sensor.attributes.calculation = {
      setting_w: setting, meter_fallback_w: adjustment, pv_charge_w: 0, surplus_w: 0,
      grid_consumer_w: 0, limits_w: 0,
    };
    const rendered = card.render();
    assert.ok(rendered.includes(`<strong>${target < 0 ? '−' : ''}${Math.abs(target).toLocaleString()} W</strong>`));
    assert.ok(rendered.includes(`<dd>+${setting.toLocaleString()} W</dd>`));
    const fallback = rendered.match(/<dt>Meter fallback<\/dt>\s*<dd>([^<]+)<\/dd>\s*<dd class="calculation-detail">Adjustment while site load is uncertain/);
    assert.equal(fallback?.[1], `−${Math.abs(adjustment).toLocaleString()} W`);
    assert.ok(!rendered.includes('<dt>Site load</dt>'));
  }
});

test('History hides private details from a failed recorder request', async () => {
  const { card, states, prefix } = setup();
  card.setConfig({ ...card.config, view: 'history' });
  for (const key of ['grid_energy_cost', 'grid_energy_revenue']) {
    states[`sensor.${prefix}_${key}`] = { state: '1', attributes: {} };
  }
  card.hass.callWS = async () => { throw new Error('private-history-endpoint'); };
  card.render();
  await new Promise(setImmediate);
  const output = card.render();
  assert.doesNotMatch(output, /private-history-endpoint/);
  assert.match(output, /Unable to load cost statistics/);
});

async function recoveryCard(t, fields, admin = true) {
  let status = {
    connected: true, mode: 'off', latched: false, blocker: null, cleanup: [],
    migration_pending: false, conflicts: [], required_unavailable: [], ...fields,
  };
  const fixture = await connectGx(t, () => status);
  const { card, templates, states, prefix } = fixture;
  states[`select.${prefix}_control_mode`].state = status.mode;
  card.hass = { ...card.hass, user: { is_admin: admin } };
  return {
    ...fixture,
    update(fields) { status = { ...status, ...fields }; },
    render() {
      templates.length = 0;
      return card.render();
    },
    mode(name) { return modes(templates).find(node => binding(node, 'data-mode') === name); },
    action(label) {
      return templates.find(node => node.strings.join('').includes('<button') && node.rendered.includes(label));
    },
  };
}

test('Clearing the stop leaves Off until a separate mode choice', async t => {
  const { calls, render, action, mode, update, prefix } = await recoveryCard(t, {
    latched: true, stop_id: 'stop-secret', previous_mode: 'manual',
  });
  const output = render();
  assert.doesNotMatch(output, /stop-secret|Resume previous/);
  assert.equal(binding(mode('manual'), '?disabled'), true);
  binding(mode('manual'), '@click')();
  assert.deepEqual(calls, []);

  update({ latched: false, stop_id: null, previous_mode: null });
  await binding(action('Clear stop to Off'), '@click')();
  assert.deepEqual(plain(calls), [['victron_charge_control', 'release_gx_stop', { stop_id: 'stop-secret' }]]);
  assert.doesNotMatch(render(), /Clear stop to Off/);
  assert.equal(binding(mode('off'), 'aria-pressed'), true);
  assert.equal(binding(mode('manual'), '?disabled'), false);
  await binding(mode('manual'), '@click')();
  assert.deepEqual(plain(calls[1]), ['select', 'select_option', {
    entity_id: `select.${prefix}_control_mode`, option: 'manual',
  }]);
});

test('Missing or blocked GX status prevents active mode selections in Overview and Settings but leaves Off available', async t => {
  for (const fields of [
    { connected: false }, { migration_pending: true }, { blocker: 'Unavailable GX readings: soc' },
    { cleanup: ['ram'] }, { conflicts: ['Dynamic ESS enabled'] }, { latched: true },
  ]) {
    const { card, calls, render, mode } = await recoveryCard(t, fields);
    for (const view of ['overview', 'settings']) {
      card.setConfig({ ...card.config, view });
      render();
      assert.equal(binding(mode('off'), '?disabled'), false);
      assert.equal(binding(mode('auto'), '?disabled'), true);
      binding(mode('auto'), '@click')();
    }
    assert.deepEqual(calls, []);
  }
  const { card, templates } = await connectGx(t, null);
  card.render();
  assert.equal(binding(modes(templates)[1], '?disabled'), true);
});

test('Settings keeps the trip reason and cleanup current in the dialog while gating release', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const { card, action, render, update } = await recoveryCard(t, {
    latched: true, stop_id: 'stop-secret', reason: 'GX connection lost', cleanup: ['ram', 'private-key'],
  });
  card.setConfig({ ...card.config, view: 'settings' });
  const blocked = render();
  assert.match(messageText(blocked), /Safety stop GX connection lost/);
  assert.match(messageText(blocked), /Pending cleanup RAM grid setpoint/);
  assert.doesNotMatch(blocked, /stop-secret|private-key/);
  assert.equal(binding(action('Clear stop to Off'), '?disabled'), true);

  update({ cleanup: [] });
  t.mock.timers.tick(5000);
  await new Promise(setImmediate);
  const ready = render();
  assert.match(messageText(ready), /Safety stop GX connection lost/);
  assert.doesNotMatch(ready, /Pending cleanup/);
  assert.equal(binding(action('Clear stop to Off'), '?disabled'), false);
});

test('A stale stop button cannot clear a stop after losing admin access', async t => {
  const { card, calls, render, action } = await recoveryCard(t, { latched: true, stop_id: 'stop-secret' });
  render();
  const release = binding(action('Clear stop to Off'), '@click');
  card.hass = { ...card.hass, user: { is_admin: false } };
  assert.match(render(), /administrator/);
  assert.equal(action('Clear stop to Off'), undefined);
  await release();
  assert.deepEqual(calls, []);
});

test('An admin cannot clear a stop without its identifier', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const { calls, render, action, update } = await recoveryCard(t, { latched: true, stop_id: 'stop-secret' });
  render();
  const release = binding(action('Clear stop to Off'), '@click');
  update({ stop_id: null });
  t.mock.timers.tick(5000);
  await new Promise(setImmediate);
  render();
  assert.equal(action('Clear stop to Off'), undefined);
  await release();
  assert.deepEqual(calls, []);
});

test('A stop cannot be cleared until the GX and cleanup are ready', async t => {
  for (const fields of [
    { connected: false }, { migration_pending: true }, { blocker: 'Unavailable GX readings: soc' },
    { cleanup: ['ram'] }, { conflicts: ['Dynamic ESS enabled'] },
  ]) {
    const { render, action, calls } = await recoveryCard(t, {
      latched: true, stop_id: 'stop-secret', ...fields,
    });
    render();
    const button = action('Clear stop to Off');
    if (button) {
      assert.equal(binding(button, '?disabled'), true);
      await binding(button, '@click')();
    }
    assert.deepEqual(calls, []);
  }
});

test('A rejected release refreshes the stop, hides private errors and prevents duplicate or stale actions', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { card, calls, render, action, update } = await recoveryCard(t, {
    latched: true, stop_id: 'stop-a',
  });
  const notifications = [];
  card.hass.callService = async (domain, service, data, _target, notifyOnError = true) => {
    calls.push([domain, service, data]);
    const error = new Error('private-service-error');
    if (notifyOnError) notifications.push(error.message);
    throw error;
  };
  render();
  const release = binding(action('Clear stop to Off'), '@click');
  update({ stop_id: 'stop-b' });
  const pending = release();
  render();
  assert.equal(binding(action('Clear stop to Off'), '?disabled'), true);
  await release();
  await pending;
  const output = render();
  assert.deepEqual(notifications, []);
  assert.doesNotMatch(output, /private-service-error|stop-a|stop-b/);
  assert.match(output, /Check the latest GX status/);
  await release();
  assert.deepEqual(plain(calls), [['victron_charge_control', 'release_gx_stop', { stop_id: 'stop-a' }]]);
});

test('Resuming previous Auto preserves the edited plan and consumes the offer', async t => {
  const { calls, render, action, update } = await recoveryCard(t, { resume_mode: 'auto' });
  for (const text of [render(), openCardHelp('overview', 'Mode')]) {
    assert.match(text, /keeps your saved plan.*pending tariff change.*Auto recalculates.*available prices/i);
  }
  const resume = binding(action('Resume previous Auto'), '@click');
  update({ resume_mode: null, mode: 'auto' });
  await resume();
  assert.doesNotMatch(render(), /Resume previous/);
  await resume();
  assert.deepEqual(plain(calls), [['victron_charge_control', 'resume_gx_mode', { mode: 'auto' }]]);
});

for (const [mode, label] of [['force_charge', 'Force Charge'], ['force_discharge', 'Force Discharge']]) {
  test(`Resuming ${label} requires explicit confirmation`, async t => {
    const { calls, render, action, browser } = await recoveryCard(t, { resume_mode: mode });
    render();
    const resume = binding(action(`Resume previous ${label}`), '@click');
    let confirmed = false;
    browser.confirm = message => {
      assert.ok(message.includes(label));
      return confirmed;
    };
    await resume();
    assert.deepEqual(calls, []);
    confirmed = true;
    await resume();
    assert.deepEqual(plain(calls), [['victron_charge_control', 'resume_gx_mode', { mode, confirm_force: true }]]);
  });
}

test('Selecting a new mode consumes the migration offer through the original entity', async t => {
  const { card, calls, mode, action, render, update, prefix } = await recoveryCard(t, { resume_mode: 'manual' });
  card.setConfig({ ...card.config, view: 'settings' });
  render();
  const resume = binding(action('Resume previous Manual'), '@click');
  update({ mode: 'auto', resume_mode: null });
  await binding(mode('auto'), '@click')();
  assert.doesNotMatch(render(), /Resume previous/);
  await resume();
  assert.deepEqual(plain(calls), [['select', 'select_option', {
    entity_id: `select.${prefix}_control_mode`, option: 'auto',
  }]]);
});

test('A missing feed-in reading blocks the first mode choice, even after declining Resume', async t => {
  for (const fields of [{ resume_mode: 'auto' }, { requires_manual_activation: true, resume_mode: null }]) {
    const { card, calls, render, mode, action } = await recoveryCard(t, {
      ...fields, required_unavailable: ['feed_in'],
    });
    for (const view of ['overview', 'settings', 'history', 'plan']) {
      card.setConfig({ ...card.config, view });
      const output = render();
      assert.match(output, /Control blocked/);
      assert.match(output, /Unavailable GX readings — Maximum feed-in/);
      if (view === 'history' || view === 'plan') continue;
      assert.equal(binding(mode('off'), '?disabled'), false);
      const buttons = [mode('manual'), mode('auto'), mode('force_charge'), mode('force_discharge')];
      if (fields.resume_mode) buttons.push(action('Resume previous Auto'));
      for (const button of buttons) {
        assert.equal(binding(button, '?disabled'), true);
        await binding(button, '@click')();
      }
    }
    assert.deepEqual(calls, []);
  }
  for (const [current, label] of [['off', 'Control off'], ['manual', 'mdi:lan-connect']]) {
    const { render, mode } = await recoveryCard(t, {
      mode: current, requires_manual_activation: false, required_unavailable: ['feed_in'],
    });
    assert.ok(render().includes(label));
    assert.doesNotMatch(render(), /Control blocked/);
    assert.equal(binding(mode('auto'), '?disabled'), false);
  }
});

test('Resuming requires administrator access and all required GX readings', async t => {
  for (const [admin, fields] of [[false, {}], [true, { required_unavailable: ['soc'] }], [true, { latched: null }]]) {
    const { render, action, calls } = await recoveryCard(t, { resume_mode: 'manual', ...fields }, admin);
    const output = render();
    if (!admin) assert.match(output, /administrator/);
    const resume = action('Resume previous Manual');
    assert.equal(binding(resume, '?disabled'), true);
    await binding(resume, '@click')();
    assert.deepEqual(calls, []);
  }
});

test('Previous Force also requires confirmation when selected from the ordinary mode buttons', async t => {
  const { calls, render, mode, browser } = await recoveryCard(t, { resume_mode: 'force_charge' });
  render();
  browser.confirm = () => false;
  await binding(mode('force_charge'), '@click')();
  assert.deepEqual(calls, []);
});

test('A stalled refresh after release cannot lock out mode selection after a fresh poll', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const { card, action, mode, render } = await recoveryCard(t, { latched: true, stop_id: 'stop-a' });
  render();
  card.hass.callWS = () => new Promise(() => {});
  binding(action('Clear stop to Off'), '@click')();
  await new Promise(setImmediate);
  render();
  assert.equal(binding(mode('auto'), '?disabled'), true);
  card.hass.callWS = async () => ({ connected: true, mode: 'off', latched: false, blocker: null, cleanup: [] });
  t.mock.timers.tick(5000);
  await new Promise(setImmediate);
  render();
  assert.equal(binding(mode('auto'), '?disabled'), false);
});

test('Mode help explains Off, separate stop release and one-time Auto resume', () => {
  const output = openCardHelp('overview', 'Mode');
  assert.match(output, /stops refreshing/i);
  assert.match(output, /Clear stop to Off/);
  assert.match(output, /Resume previous Auto/);
});

test('Diagnostics is the fifth editor view and keeps Settings as the default', () => {
  const { card, editor, templates } = setup();
  editor.setConfig(card.constructor.getStubConfig());
  assert.match(editor.render(), /value="settings" \?selected=true[\s\S]*value="diagnostics"/);
  const select = templates.find(node => node.strings.join('').includes('<select id="view"'));
  binding(select, '@change')({ target: { value: 'diagnostics' } });
  card.setConfig(editor.lastEvent.detail.config);
  assert.match(card.render(), /<span>Diagnostics<\/span>/);
  assert.match(card.render(), /administrator/i);
});

const recordingType = 'victron_charge_control/recording';
const idle = () => ({
  settings: { profile: 'high_detail', duration_minutes: 60 },
  status: { active: false, last_error: null, storage_bytes: 0, recording_count: 0 },
  recordings: [],
});

async function diagnostics(t, reply, admin = true) {
  const { card, templates, browser } = setup({ mode: null });
  const connection = new EventTarget();
  const messages = [];
  card.setConfig({ view: 'diagnostics' });
  card.hass = { ...card.hass, user: { is_admin: admin }, connection, callWS: async message => {
    if (message.type === 'victron_charge_control/gx_control_status') return { connected: false, mode: 'off' };
    messages.push({ ...message });
    return reply(message);
  } };
  card.connectedCallback();
  t.after(() => card.disconnectedCallback());
  await new Promise(setImmediate);
  const read = () => {
    templates.length = 0;
    return card.render().replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ');
  };
  function control(label, event = '@click') {
    read();
    const template = templates.find(node => node.rendered.includes(label) && node.strings.some(s => s.endsWith(event + '=')));
    assert.ok(template, label);
    return binding(template, event);
  }
  return { card, read, control, messages, connection, browser };
}

test('Diagnostics only requests recording data for an administrator in this view', async t => {
  const ordinary = await diagnostics(t, idle, false);
  assert.match(ordinary.read(), /administrator/);
  assert.deepEqual(ordinary.messages, []);
  const { card, read, messages } = await diagnostics(t, idle);
  assert.match(card.render(), /mdi:lan-disconnect/);
  assert.match(read(), /Start recording/);
  assert.deepEqual(messages, [{ type: recordingType, action: 'status' }]);
  card.setConfig({ view: 'settings' });
  card.updated();
  assert.doesNotMatch(read(), /Start recording/);
});

test('Diagnostics shares presets, custom durations and all three sampling profiles across cards', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const shared = idle();
  function reply({ action, type, ...settings }) {
    if (action === 'configure') Object.assign(shared.settings, settings);
    return structuredClone(shared);
  }
  const first = await diagnostics(t, reply);
  const second = await diagnostics(t, reply);
  const text = first.read();
  for (const label of ['15 min', '1 h', '6 h', '24 h', 'High Detail · 1 s', 'Standard · 5 s', 'Long Term · 30 s']) {
    assert.ok(text.includes(label), label);
  }
  await first.control('>6 h<')();
  await first.control('Measurement profile', '@change')({ target: { value: 'standard' } });
  assert.deepEqual(shared.settings, { duration_minutes: 360, profile: 'standard' });
  await first.control('Duration in minutes', '@change')({ target: { value: '47' } });
  await first.control('Measurement profile', '@change')({ target: { value: 'long_term' } });
  assert.deepEqual(shared.settings, { duration_minutes: 47, profile: 'long_term' });
  t.mock.timers.tick(5000);
  await new Promise(setImmediate);
  assert.match(second.card.render(), /\.value=47/);
  assert.match(second.card.render(), /\.value=long_term/);
});

const activeRecording = {
  active: true, profile: 'standard', duration_minutes: 15, started_at: '2026-10-25T01:02:03.123Z',
  elapsed_seconds: 31, remaining_seconds: 869, size_bytes: 4321, storage_bytes: 4321,
  samples: 5, expected_samples: 6, dropped_samples: 1, dropped_events: 2, unknown_loss: true,
  session_id: '0123456789abcdef0123456789abcdef', last_error: null, recording_count: 0,
};

test('Recording starts once, shows progress during a GX outage and can stop early after reopening', async t => {
  const recorder = idle();
  function reply({ action }) {
    if (action === 'start') recorder.status = activeRecording;
    if (action === 'stop') recorder.status = idle().status;
    return structuredClone(recorder);
  }
  const first = await diagnostics(t, reply);
  const start = first.control('Start recording');
  await Promise.all([start(), start()]);
  assert.equal(first.messages.filter(m => m.action === 'start').length, 1);
  first.card.disconnectedCallback();
  const next = await diagnostics(t, reply);
  const output = next.read();
  assert.match(next.card.render(), /<progress aria-label="Recording progress" value=31\s+max=900>/);
  for (const label of ['Control blocked', 'Standard · 5 s', 'Elapsed 00:00:31', 'Remaining 00:14:29',
    'Samples 5 / 6', 'Dropped samples 1', 'Dropped events 2', 'Unknown loss', '4.3 kB']) {
    assert.ok(output.includes(label), label);
  }
  assert.doesNotMatch(output, /Start recording/);
  await next.control('Stop & Save')();
  assert.match(next.read(), /Start recording/);
});

const completed = {
  session_id: '0123456789abcdef0123456789abcdef', started_at: '2026-10-25T01:02:03.123456+00:00',
  reason: 'completed', duration_seconds: 900, profile: 'standard', size_bytes: 1230000,
  samples: 179, expected_samples: 180, dropped_samples: 1, dropped_events: 0, unknown_loss: false,
  total_rows: 300,
};

test('Recording catalog shows time, outcome, duration, profile, size and sample coverage after timed completion', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const session = idle();
  session.status = activeRecording;
  const { read, messages } = await diagnostics(t, () => structuredClone(session));
  assert.match(read(), /Stop & Save/);
  session.status = { ...idle().status, recording_count: 1, storage_bytes: 1230000 };
  session.recordings = [completed];
  t.mock.timers.tick(5000);
  await new Promise(setImmediate);
  const output = read();
  for (const label of ['2026-10-25', 'Completed', '00:15:00', 'Standard · 5 s', '1.2 MB', '179 / 180', 'Inspect']) {
    assert.ok(output.includes(label), label);
  }
  assert.ok(messages.every(m => m.action === 'status'));
});

const catalog = { ...idle(), recordings: [completed] };
const baseline = {
  sequence: 0, timestamp: '2026-10-25T01:02:03.123456+00:00', local_offset: '+01:00',
  kind: 'baseline', elapsed_seconds: 0, data: {
    grid_power: { value: 0, unit: 'W', state: 'valid', source: 'gx', reported_at: null,
      received_at: '2026-10-25T01:02:02.923456+00:00', age_seconds: 0.2 },
    soc: { value: null, unit: '%', state: 'unavailable', source: 'gx', reported_at: null,
      received_at: null, age_seconds: null },
  },
};
const gap = {
  sequence: 1, timestamp: '2026-10-25T01:02:08.123456+00:00', local_offset: '+01:00',
  kind: 'gap', elapsed_seconds: 5, data: {
    from_seconds: 0, to_seconds: 5, dropped_samples: 1, dropped_events: 2, unknown_loss: true,
  },
};

test('Recording inspection distinguishes a true zero, an unavailable source and a missed row', async t => {
  const { read, control, messages } = await diagnostics(t, message =>
    message.type === recordingType ? catalog : { rows: [baseline, gap], next_offset: null });
  await control('Inspect')();
  assert.equal(messages.at(-1).type, recordingType + '_details');
  assert.equal(messages.at(-1).session_id, completed.session_id);
  const output = read();
  for (const label of ['Grid power 0 W', 'SOC unavailable', 'UTC+01:00', '01:02:02.923456 UTC', '0.2 s']) {
    assert.ok(output.includes(label), label);
  }
  assert.doesNotMatch(output, /SOC 0/);
  await control('Recorded row', '@change')({ target: { value: '1' } });
  assert.match(read(), /Gap.*0 s.*5 s.*Dropped samples 1.*Dropped events 2.*Unknown loss/);
  assert.doesNotMatch(read(), /Grid power 0 W/);
});

test('Recording pages load on demand and late details stay hidden after a disconnect', async t => {
  let resolveLast;
  const { read, control, messages, connection } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.offset === 0) return { rows: [baseline], next_offset: message.limit };
    return new Promise(resolve => { resolveLast = resolve; });
  });
  await control('Inspect')();
  const limit = messages.at(-1).limit;
  assert.ok(limit > 0 && limit <= 100);
  const pending = control('Page number', '@change')({ target: { value: '3' } });
  assert.equal(messages.at(-1).offset, limit * 2);
  connection.dispatchEvent(new Event('disconnected'));
  resolveLast({ rows: [baseline], next_offset: null });
  await pending;
  assert.doesNotMatch(read(), /Grid power 0 W|Inspect|Start recording/);
  connection.dispatchEvent(new Event('ready'));
  await new Promise(setImmediate);
  assert.match(read(), /Inspect/);
  assert.doesNotMatch(read(), /Grid power 0 W/);
});

test('Diagnostics reports a duplicate start without losing the running session or exposing private errors', async t => {
  const recorder = idle();
  const { control, read } = await diagnostics(t, ({ action }) => {
    if (action === 'start') {
      recorder.status = activeRecording;
      throw { code: 'recording_already_running', message: 'private-error' };
    }
    if (action === 'stop') throw new Error('private-error');
    return structuredClone(recorder);
  });
  await control('Start recording')();
  await new Promise(setImmediate);
  assert.match(read(), /already running/);
  await control('Stop & Save')();
  assert.match(read(), /Recording request failed/);
  assert.doesNotMatch(read(), /private-error/);
});

test('Diagnostics reports storage errors separately from GX status and rejects invalid durations locally', async t => {
  const recorder = idle();
  recorder.status.last_error_code = 'recording_insufficient_space';
  recorder.status.last_error = 'private-error';
  const { control, read, messages } = await diagnostics(t, () => recorder);
  assert.match(read(), /Control blocked.*Insufficient recording space/);
  assert.doesNotMatch(read(), /private-error/);
  recorder.status.last_error_code = 'private-error-code';
  assert.match(read(), /Recording failed/);
  assert.doesNotMatch(read(), /private-error/);
  const duration = control('Duration in minutes', '@change');
  for (const value of ['14', '1441', '120.5', '']) {
    await duration({ target: { value } });
    await control('Start recording')();
    assert.match(read(), /15 to 1440/);
  }
  assert.ok(messages.every(m => m.action === 'status'));
});

test('Diagnostics hides cached evidence immediately when access is revoked or the HA connection changes', async t => {
  const { card, control, read } = await diagnostics(t, message =>
    message.type === recordingType ? catalog : { rows: [baseline], next_offset: null });
  await control('Inspect')();
  assert.match(read(), /Grid power 0 W/);
  const hass = card.hass;
  card.hass = { ...hass, connection: new EventTarget() };
  assert.doesNotMatch(read(), /Grid power 0 W|Inspect|Start recording/);
  card.hass = { ...hass, user: { is_admin: true, is_active: false } };
  assert.doesNotMatch(read(), /Grid power 0 W|Inspect|Start recording/);
});

test('Diagnostics waits for a custom duration when Start immediately follows the edit', async t => {
  const recorder = idle();
  let save;
  const { control, read } = await diagnostics(t, message => {
    if (message.action === 'configure') return new Promise(resolve => {
      save = () => {
        recorder.settings.duration_minutes = message.duration_minutes;
        resolve(recorder);
      };
    });
    if (message.action === 'start') {
      recorder.status = { ...activeRecording, remaining_seconds: recorder.settings.duration_minutes * 60 };
    }
    return structuredClone(recorder);
  });
  const changing = control('Duration in minutes', '@change')({ target: { value: '38' } });
  const starting = control('Start recording')();
  save();
  await Promise.all([changing, starting]);
  assert.match(read(), /Remaining 00:38:00/);
});

test('Recording timeline separates requested, effective, observed and measured power from a GX stop', async t => {
  const command = { ...baseline, kind: 'command', data: {
    role: 'ram', transition: 'confirmed', command_id: 'cmd-1', decision_id: 'decision-2',
    requested: -3000, effective: -400, observed: { value: -400, state: 'valid', received_at: baseline.timestamp },
    measured: { grid_power: baseline.data.grid_power, battery_power: { state: 'missing', value: null } },
    device: { minimum: -32767, maximum: 32767, step: 1 }, limits: { feed_in: 400 },
    reads: 1, delay_seconds: 0.6, refresh: true, sent_at: baseline.timestamp,
  } };
  const safety = { ...baseline, kind: 'safety', sequence: 1, data: {
    connected: false, channels: { observer: false, hub: true }, mode: 'off', latched: true, previous_mode: 'manual',
    reason: 'GX connection lost', blocker: 'GX disconnected', cleanup: ['ram'], required_unavailable: ['soc'],
    warnings: { ram: 'Verification mismatch' }, stop_id: 'private-id', last_communication: baseline.timestamp,
  } };
  const { read, control } = await diagnostics(t, message =>
    message.type === recordingType ? catalog : { rows: [command, safety], next_offset: null });
  await control('Inspect')();
  for (const label of ['RAM grid setpoint · confirmed', 'Requested −3000 W', 'Effective −400 W',
    'Observed −400 W', 'Measured grid 0 W', 'Measured battery missing', 'Refresh', '0.6 s',
    'cmd-1', 'decision-2', 'matching observation', 'writer', 'achieved power']) {
    assert.ok(read().includes(label), label);
  }
  await control('Recorded row', '@change')({ target: { value: '1' } });
  assert.match(read(), /GX safety stop.*GX connection lost.*GX disconnected/);
  assert.match(read(), /Observer disconnected/);
  assert.match(read(), /Pending cleanup RAM grid setpoint/);
  assert.match(read(), /Verification mismatch/);
  assert.doesNotMatch(read(), /private-id|Recording error/);
});

test('GX commands retain their decision across later dispatches and page boundaries', async t => {
  const command = (sequence, decision_id) => ({ ...baseline, sequence, kind: 'command', data: {
    role: 'ram', transition: 'sent', decision_id,
    measured: { grid_power: baseline.data.grid_power, battery_power: baseline.data.grid_power },
  } });
  const decision = (sequence, decision_id, target_setpoint_w) => ({
    ...baseline, sequence, kind: 'decision', data: { decision_id, target_setpoint_w, revision: 'r1' },
  });
  const page = {
    rows: [command(10, 'next'), decision(11, 'next', 500), command(12, 'first'), command(13, 'lost')],
    linked_decisions: { first: decision(1, 'first', 3000) },
    revisions: { r1: { values: { min_soc: 25 } } },
    preceding_decision: decision(9, 'prior', -1000),
  };
  const { read, control } = await diagnostics(t, message => message.type === recordingType ? catalog : page);
  await control('Inspect')();
  assert.match(read(), /Linked decision #11.*Target Setpoint 500 W/);
  await control('Recorded row', '@change')({ target: { value: '2' } });
  assert.match(read(), /Linked decision #1 .*Target Setpoint 3000 W.*Min SOC 25%/);
  await control('Recorded row', '@change')({ target: { value: '3' } });
  assert.match(read(), /Linked decision unavailable/);
  assert.doesNotMatch(read(), /Target Setpoint/);
});

test('GX timeline distinguishes inactive RAM, actual zero, zero export and unlimited feed-in', async t => {
  const measured = { grid_power: baseline.data.grid_power, battery_power: baseline.data.grid_power };
  const rows = [
    { role: 'ram', requested: 0, effective: 0, observed: { value: null, state: 'inactive' } },
    { role: 'feed_in', requested: 0, effective: 0, observed: { value: -1, state: 'valid' } },
  ].map((data, sequence) => ({
    ...baseline, sequence, kind: 'command', data: { ...data, measured, transition: 'readback' },
  }));
  const { read, control } = await diagnostics(t, message =>
    message.type === recordingType ? catalog : { rows, next_offset: null });
  await control('Inspect')();
  assert.match(read(), /Effective 0 W Observed inactive/);
  assert.match(read(), /Decision unavailable/);
  await control('Recorded row', '@change')({ target: { value: '1' } });
  assert.match(read(), /Effective 0 W \(zero export\) Observed Unlimited \(−1\)/);
});

test('Diagnostics manages retention, protection and explicit deletion of saved recordings', async t => {
  const shared = structuredClone(catalog);
  Object.assign(shared.settings, { retention_days: 7, recording_limit: 20, storage_limit_mb: 500 });
  const { read, messages, control } = await diagnostics(t, ({ action, type, ...data }) => {
    if (action === 'configure') Object.assign(shared.settings, data);
    if (type === recordingType + '_manage') {
      assert.equal(data.session_id, completed.session_id);
      if (action === 'delete' && data.confirm) shared.recordings = [];
      else shared.recordings[0].protected = action === 'protect';
    }
    return structuredClone(shared);
  });
  assert.match(read(), /99.4%/);
  for (const [label, key, value] of [
    ['Retention days', 'retention_days', 8], ['Storage limit', 'storage_limit_mb', 200],
    ['Recording limit', 'recording_limit', 10],
  ]) {
    await control(label, '@change')({ target: { value: String(value) } });
    assert.equal(shared.settings[key], value);
  }
  await control('Protect Recording')();
  assert.match(read(), /Protected/);
  await control('Unprotect')();
  assert.equal(shared.recordings[0].protected, false);
  await control('Delete recording')();
  assert.equal(messages.filter(m => m.action === 'delete').length, 0);
  await control('Cancel deletion')();
  assert.doesNotMatch(read(), /Confirm deletion/);
  await control('Delete recording')();
  await control('Confirm deletion')();
  assert.match(read(), /No saved recordings/);
  assert.equal(messages.filter(m => m.action === 'delete' && m.confirm).length, 1);
});

test('A selected reading explains its previous decision with the original settings and time', async t => {
  const decision = {
    ...baseline, sequence: 10, kind: 'decision',
    data: {
      decision_id: 'd1', revision: 'r1', soc: 20.1, provisional_action: 'discharge',
      confirmed_action: 'discharge', desired_action: 'discharge', dispatch: 'discharge',
      reasons: ['solar_only'], demand: { discharge: true, min_soc: 20, hysteresis: 2 },
      previous_latches: { discharge_solar_only: true }, latches: { discharge_solar_only: true },
      calculation: { setting_w: 0, surplus_w: -1500, limits_w: 0 },
      unconstrained_w: -1500, target_setpoint_w: -1500, sell_ct_per_kwh: 3,
    },
  };
  const page = {
    preceding_decision: decision,
    revisions: { r1: { revision: 'r1', origin: 'user', values: { min_soc: 20, charge_allowed: true } } },
    rows: [
      { ...gap, sequence: 11, kind: 'sample', data: baseline.data },
      { ...gap, sequence: 12, kind: 'settings', data: {
        revision: 'r2', values: { min_soc: 25 }, origin: 'automation', changes: { min_soc: { old: 20, new: 25 } },
      } },
      { ...decision, sequence: 13, data: { ...decision.data, revision: null } },
    ],
  };
  const { read, control } = await diagnostics(t, message => message.type === recordingType ? catalog : page);
  await control('Inspect')();
  for (const text of ['Last decision', '01:02:03.123456 UTC', '01:02:08.123456 UTC', 'Solar only',
    'Desired Action discharge', 'Target Setpoint -1500 W', 'Base power 0 W', 'Solar surplus -1500 W',
    'Min SOC 20%', 'Sell 3 ct/kWh']) assert.ok(read().includes(text), text);
  assert.doesNotMatch(read(), /Min SOC 25%/);
  await control('Recorded row', '@change')({ target: { value: '1' } });
  assert.match(read(), /automation.*Min SOC.*20%.*25%/);
  assert.match(read(), /Settings at decision.*Min SOC 20%/);
  await control('Recorded row', '@change')({ target: { value: '2' } });
  assert.match(read(), /Settings unavailable/);
});

test('Diagnostics saves a selected history window and shows a private marker at its exact time', async t => {
  const recorder = idle();
  Object.assign(recorder.settings, { ring_enabled: false, ring_minutes: 15 });
  const marker = {
    sequence: 0, timestamp: '2026-10-25T01:03:04.123456+00:00', local_offset: '+01:00',
    elapsed_seconds: 18, kind: 'marker', data: {}, has_note: true,
  };
  const { card, read, messages, control } = await diagnostics(t, ({ action, type, ...data }) => {
    if (type === recordingType + '_details') return { rows: [marker], next_offset: null };
    if (action === 'configure') Object.assign(recorder.settings, data);
    if (recorder.settings.ring_enabled) {
      Object.assign(recorder.status, { ring_coverage_seconds: 75.1, ring_memory_limited: true });
    }
    if (action === 'save') recorder.recordings = [{
      ...completed, reason: 'ring', ended_at: '2026-10-25T01:03:18.123456+00:00', truncated: true,
    }];
    return structuredClone(recorder);
  });
  const calls = [];
  const note = 'Check the meter';
  card.hass = { ...card.hass, callApi: async (...args) => {
    calls.push(args);
    return args[0] === 'POST' ? structuredClone(recorder) : { 0: note };
  } };
  assert.doesNotMatch(read(), /Save Recent History|Mark Event/);
  await control('Enable ring buffer')();
  await control('Buffer duration', '@change')({ target: { value: '30' } });
  assert.equal(recorder.settings.ring_minutes, 30);
  assert.match(read(), /00:01:15 available.*32 MB/);
  assert.match(read(), /credentials or identifiers/);
  control('Private note', '@input')({ target: { value: note } });
  await control('Mark Event')();
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [['POST', 'victron_charge_control/markers', { comment: note }]]);
  assert.ok(!JSON.stringify(messages).includes(note));
  control('Lookback', '@input')({ target: { value: '3' } });
  await control('Save Recent History')();
  assert.deepEqual(messages.find(m => m.action === 'save'), {
    type: recordingType, action: 'save', lookback_minutes: 3,
  });
  assert.match(read(), /Recent history · Truncated.*01:03:18.123456 UTC/);
  assert.doesNotMatch(read(), /Check the meter/);
  await control('Inspect')();
  assert.deepEqual(calls[1], ['GET', `victron_charge_control/markers?session_id=${completed.session_id}&offset=0&limit=50`]);
  assert.match(read(), /01:03:04.123456 UTC.*Check the meter/);
});

test('Clearing the ring also resets the pending lookback and private note', async t => {
  const recorder = idle();
  Object.assign(recorder.settings, { ring_enabled: true, ring_minutes: 15 });
  recorder.status.ring_coverage_seconds = 42;
  const { read, messages, control } = await diagnostics(t, ({ action, type, ...data }) => {
    if (action === 'configure') Object.assign(recorder.settings, data);
    return structuredClone(recorder);
  });
  for (const value of ['3', '61']) {
    control('Lookback', '@input')({ target: { value } });
    control('Private note', '@input')({ target: { value: 'discard' } });
    await control('Disable and clear ring buffer')();
    await control('Enable ring buffer')();
    assert.doesNotMatch(read(), /Choose 1 to 60/);
    await control('Save Recent History')();
    await control('Mark Event')();
  }
  assert.deepEqual(messages.filter(m => ['save', 'mark'].includes(m.action)),
    ['save', 'mark', 'save', 'mark'].map(action => ({ type: recordingType, action })));
});

test('An incomplete numeric lookback does not save all buffered history', async t => {
  const recorder = idle();
  Object.assign(recorder.settings, { ring_enabled: true, ring_minutes: 5 });
  recorder.status.ring_coverage_seconds = 42;
  const { read, messages, control } = await diagnostics(t, () => recorder);
  control('Lookback', '@input')({ target: { value: '', validity: { badInput: true } } });
  assert.match(read(), /Choose 1 to 60/);
  await control('Save Recent History')();
  assert.ok(!messages.some(m => m.action === 'save'));
});

test('Recording export previews a filtered range before authenticated copy and local download', async t => {
  const { card, control, read, browser } = await diagnostics(t, () => catalog);
  const copied = [], requests = [], downloads = [], revoked = [];
  browser.navigator = { clipboard: { async writeText(text) { copied.push(text); } } };
  browser.document = { createElement: tag => {
    assert.equal(tag, 'a');
    return { click() { downloads.push([this.href, this.download]); } };
  } };
  browser.URL = { createObjectURL: blob => 'blob:' + blob.size, revokeObjectURL: url => revoked.push(url) };
  card.hass = { ...card.hass, fetchWithAuth: async (url, options) => {
    assert.equal(url, '/api/victron_charge_control/export');
    assert.equal(options.method, 'POST');
    const request = JSON.parse(options.body);
    requests.push(request);
    if (request.action === 'report') return Response.json({ report: 'Filtered Markdown' });
    if (request.action === 'download') return new Response('zip');
    return Response.json({
      start: completed.started_at, end: '2026-10-25T01:03:00.000000+00:00', context_truncated: true,
      coverage: { samples: 9, expected_samples: 10, dropped_samples: 1, dropped_events: 0 },
      missing_context: ['preceding decision'],
    });
  } };
  await control('Export recording')();
  assert.match(read(), /consumption.*exact times.*prices/i);
  assert.doesNotMatch(read(), /Download ZIP|Copy report/);
  const start = '2026-10-25T02:02:30+01:00';
  await control('Start time', '@input')({ target: { value: start } });
  await control('Preceding seconds', '@input')({ target: { value: '60' } });
  await control('Preview export')();
  assert.deepEqual(requests[0], {
    session_id: completed.session_id, expected_rows: completed.total_rows, action: 'preview', variant: 'support', include_notes: false,
    start, context_seconds: 60,
  });
  assert.match(read(), /01:03:00.*9 \/ 10.*preceding decision/);
  await control('Copy report')();
  assert.deepEqual(copied, ['Filtered Markdown']);
  assert.deepEqual(requests[1], { ...requests[0], action: 'report' });
  await control('Include note text', '@change')({ target: { checked: true } });
  assert.doesNotMatch(read(), /Download ZIP/);
  await control('Preview export')();
  await control('Download ZIP')();
  assert.deepEqual(requests.at(-1), { ...requests[0], action: 'download', include_notes: true });
  assert.deepEqual(downloads, [['blob:3', 'victron-support.zip']]);
  assert.deepEqual(revoked, ['blob:3']);
  await control('Preview export')();
  assert.equal(requests.at(-1).include_notes, false);
});

test('Recording export limits unsupported downloads to unfiltered Personal originals', async t => {
  const { card, control, read, browser } = await diagnostics(t, () => catalog);
  const requests = [], downloads = [];
  browser.document = { createElement: () => ({ click() { downloads.push(this.download); } }) };
  browser.URL = { createObjectURL: () => 'blob:local', revokeObjectURL() {} };
  card.hass = { ...card.hass, fetchWithAuth: async (_, { body }) => {
    requests.push(JSON.parse(body));
    return requests.length === 1 ? new Response('private failure', { status: 409 }) : new Response('zip');
  } };
  await control('Export recording')();
  await control('Preview export')();
  assert.match(read(), /Unsupported recording format.*unfiltered Personal/);
  assert.doesNotMatch(read(), /Support\b|private failure|Copy report|Download ZIP/);
  await control('Download Personal original')();
  assert.deepEqual(requests[1], { session_id: completed.session_id, action: 'original' });
  assert.deepEqual(downloads, ['victron-personal-original.zip']);
});

test('Personal downloads ignore a late response after leaving the card', async t => {
  const { card, control, read, browser } = await diagnostics(t, () => catalog);
  const downloads = [];
  let finish;
  browser.document = { createElement: () => ({ click() { downloads.push(this.download); } }) };
  browser.URL = { createObjectURL: () => 'blob:local', revokeObjectURL() {} };
  card.hass = { ...card.hass, fetchWithAuth: async (_, { body }) => {
    const { action, variant } = JSON.parse(body);
    assert.equal(variant, 'personal');
    if (action === 'download') return new Promise(resolve => { finish = resolve; });
    return Response.json({ coverage: completed, missing_context: [] });
  } };
  await control('Export recording')();
  await control('Export variant', '@change')({ target: { value: 'personal' } });
  await control('Preview export')();
  const pending = control('Download ZIP')();
  card.disconnectedCallback();
  finish(new Response('private zip'));
  await pending;
  assert.deepEqual(downloads, []);
  assert.doesNotMatch(read(), /Download ZIP/);
});

test('Automatic capture requires visible ring consent and configures individual triggers on the server', async t => {
  const shared = idle();
  Object.assign(shared.settings, {
    automatic_enabled: false, before_minutes: 15, after_minutes: 5, cooldown_minutes: 15,
    ring_enabled: false, ring_minutes: 5, trigger_watchdog: true, trigger_feedback: false,
  });
  const reply = ({ action, type, ...options }) => {
    if (action === 'configure') Object.assign(shared.settings, options);
    return structuredClone(shared);
  };
  const { control, messages, read } = await diagnostics(t, reply);
  assert.match(read(), /Automatic recording Off/);
  assert.equal(messages.length, 1);
  await control('Enable 15 min ring and arm')();
  assert.deepEqual(messages.findLast(m => m.action === 'configure'), {
    type: recordingType, action: 'configure', automatic_enabled: true, ring_enabled: true, ring_minutes: 15,
  });
  await control('Watchdog trip')();
  await control('Battery feedback unavailable')();
  assert.equal(shared.settings.trigger_watchdog, false);
  assert.equal(shared.settings.trigger_feedback, true);
  const second = await diagnostics(t, reply);
  assert.match(second.read(), /Automatic recording Armed/);
  for (const label of ['GX disconnect', 'Repeated verification failures', 'Control conflict', 'Required sensor unavailable',
    'Repeated action changes', 'Setpoint oscillation', 'Measured import above ceiling']) assert.ok(second.read().includes(label));
  await second.control('Before incident', '@change')({ target: { value: '0' } });
  await second.control('After incident', '@change')({ target: { value: '30' } });
  await second.control('Same-fault cooldown', '@change')({ target: { value: '20' } });
  assert.equal(shared.settings.before_minutes, 0);
  assert.equal(shared.settings.after_minutes, 30);
  assert.equal(shared.settings.cooldown_minutes, 20);
  await second.control('Disarm automatic recording')();
  await second.control('Disable and clear ring buffer')();
  await second.control('Arm automatic recording')();
  assert.ok(shared.settings.automatic_enabled && !shared.settings.ring_enabled);
});

test('Diagnostics groups incident markers, shows actual coverage and labels an unsampled repeat', async t => {
  const marker = {
    version: 1, incident_id: 'incident', phase: 'trigger', fault: 'disconnect',
    timestamp: '2026-10-25T01:02:13.123Z', before_seconds: 10, requested_before_seconds: 900,
    requested_after_seconds: 300, cooldown_seconds: 900,
  };
  const repeat = { ...marker, phase: 'repeat', timestamp: '2026-10-25T01:03:03.123Z' };
  const saved = {
    ...completed, started_at: '2026-10-25T01:02:03.123Z', reason: 'stopped', automatic: true, early_stop: true,
    duration_seconds: 60, sampling_seconds: 30, incidents: [marker, repeat], timeline_limited: true,
  };
  const rows = [{ kind: 'incident', timestamp: marker.timestamp, data: marker, sequence: 0, elapsed_seconds: 10 }];
  const { read, control } = await diagnostics(t, message => message.type === recordingType
    ? { ...idle(), recordings: [saved] } : { rows });
  const output = read();
  for (const text of ['Automatic · GX disconnect', 'Post-event capture stopped early',
    'Before 00:00:10 of 00:15:00', 'After 00:00:20 of 00:05:00',
    'Repeat', 'No samples', 'Timeline limited']) assert.ok(output.includes(text), text);
  await control('Inspect')();
  assert.match(read(), /GX disconnect · Trigger · Rules v1/);
});

const chart = {
  start: completed.started_at, end: '2026-10-25T01:17:03.123456+00:00', time_zone: 'Europe/Berlin',
  series: {
    grid_power: [[baseline.timestamp, 0], [gap.timestamp, null], ['2026-10-25T01:02:09+00:00', 17500]],
    soc: [[baseline.timestamp, 20.1]], sent: [[baseline.timestamp, -1500]],
    mode: [[baseline.timestamp, 'auto']], desired_action: [[baseline.timestamp, 'discharge']],
    scheduled: [[baseline.timestamp, 'pv_charge']], plan: [[baseline.timestamp, 3]], buy_price: [[baseline.timestamp, 0.18]],
  },
  markers: [], severity: {}, findings: [],
};

test('Inspect loads bounded synchronized plots on demand and retains access to original rows', async t => {
  const { card, control, messages, read } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') return chart;
    return { rows: [baseline] };
  });
  await control('Inspect')();
  assert.ok(messages.every(message => !message.type.endsWith('_chart')));
  await control('Charts & findings')();
  assert.deepEqual(messages.at(-1), { type: recordingType + '_chart', session_id: completed.session_id });
  for (const label of ['Power', '17500', 'Grid', 'Battery', 'Solar', 'SOC', 'Setpoint', 'Sent', 'Observed',
    'Mode', 'auto', 'Desired Action', 'discharge', 'Scheduled demand', 'pv_charge', 'Fixed plan', '3', 'EUR/kWh', '01:17:03', 'UTC']) {
    assert.ok(read().includes(label), label);
  }
  const grid = card.render().match(/<path aria-label=Grid[^>]* d=([^>]+)/)[1];
  assert.equal(grid.match(/M/g).length, 2, 'missing reading splits the power trace');
  await control('Browse all rows')();
  assert.match(read(), /Grid power 0 W/);
});

const finding = {
  timestamp: gap.timestamp, sequence: 14, severity: 'observation', rule: 'Frequent SOC protection', version: 1,
  threshold: '3 entries in 600 s', evidence: 'Solar only',
};
const eventPoint = {
  row: { ...gap, kind: 'sample', sequence: 14, data: baseline.data }, previous: 13, next: 15,
  decision: { ...baseline, sequence: 10, kind: 'decision', data: {
    decision_id: 'd1', desired_action: 'discharge', revision: 'r1', target_setpoint_w: -1500,
    reasons: ['solar_only'], calculation: { setting_w: 0, surplus_w: -1500 },
  } },
  settings: { ...baseline, kind: 'settings', data: {
    revision: 'r1', origin: 'user', values: { min_soc: 20, discharge_allowed: true },
  } },
  commands: [{ ...gap, sequence: 13, kind: 'command', data: {
    decision_id: 'd1', role: 'ram', transition: 'confirmed', delay_seconds: 0.6,
    observed: { value: -1500 }, measured: { grid_power: baseline.data.grid_power, battery_power: baseline.data.grid_power },
  } }],
};

test('Finding opens the exact event, recorded protection rationale and correlated outcome across pages', async t => {
  const { control, read, messages } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') return { ...chart, severity: { observation: 1 }, findings: [finding] };
    if (message.type === recordingType + '_point') return eventPoint;
    return { rows: [baseline] };
  });
  await control('Inspect')();
  await control('Charts & findings')();
  assert.match(read(), /Critical 0.*Warning 0.*Observation 1.*Frequent SOC protection.*v1.*3 entries in 600 s.*Solar only/);
  await control('Frequent SOC protection')();
  assert.deepEqual(messages.at(-1), {
    type: recordingType + '_point', session_id: completed.session_id, sequence: 14, start: chart.start, end: chart.end,
  });
  for (const label of ['01:02:08.123456 UTC', 'Last decision #10', '01:02:03.123456 UTC',
    'Desired Action discharge', 'Solar only', 'Min SOC 20%', 'Discharge allowed Yes', 'Solar surplus -1500 W',
    'RAM grid setpoint · confirmed', 'Confirmation delay 0.6 s', 'Observed −1500 W']) {
    assert.ok(read().includes(label), label);
  }
});

test('UTC cursor across the repeated local hour narrows the chart and discards stale evidence', async t => {
  const start = '2026-10-25T00:02:03.123456+00:00';
  const end = completed.started_at;
  let resolveFirst;
  const { control, read, messages, connection } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') return {
      ...chart, start: message.start ?? start, end: message.end ?? end, series: {},
    };
    if (message.type === recordingType + '_point') {
      if (message.at === start) return new Promise(resolve => { resolveFirst = resolve; });
      return { row: { ...baseline, sequence: 555 }, previous: null, next: null, decision: null, settings: null, commands: [] };
    }
    return { rows: [baseline] };
  });
  await control('Inspect')();
  await control('Charts & findings')();
  const slide = value => control('Chart cursor', '@change')({ target: { value } });
  const slow = slide('0');
  await slide('500');
  const midpoint = '2026-10-25T00:32:03.123456Z';
  assert.deepEqual(messages.at(-1), {
    type: recordingType + '_point', session_id: completed.session_id, at: midpoint, start, end,
  });
  resolveFirst(eventPoint);
  await slow;
  assert.match(read(), /00:32:03.123456 UTC.*#555.*Decision unavailable.*No linked command/);
  assert.doesNotMatch(read(), /Last decision/);
  await control('Set start')();
  assert.deepEqual(messages.at(-1), {
    type: recordingType + '_chart', session_id: completed.session_id, start: midpoint, end,
  });
  await slide('500');
  await control('Set end')();
  assert.deepEqual(messages.at(-1), {
    type: recordingType + '_chart', session_id: completed.session_id, start: midpoint, end: '2026-10-25T00:47:03.123456Z',
  });
  await control('Whole recording')();
  await slide('1000');
  assert.equal(messages.at(-1).at, end);
  const delayed = slide('0');
  connection.dispatchEvent(new Event('disconnected'));
  connection.dispatchEvent(new Event('ready'));
  await new Promise(setImmediate);
  resolveFirst(eventPoint);
  await delayed;
  assert.doesNotMatch(read(), /Last decision|Chart cursor|Browse all rows/);
});

test('Grouped chart markers open original rows and load a selected private note over authenticated HTTP', async t => {
  const marker = { ...baseline, sequence: 12, kind: 'marker', data: {}, has_note: true };
  const markers = ['fault', 'change', 'note', 'marker', 'gap'].map((kind, i) => ({
    kind, timestamp: baseline.timestamp, sequence: 10 + i, count: i === 2 ? 11 : 1,
  }));
  Object.assign(markers[4], { gap_start: baseline.timestamp, gap_end: gap.timestamp });
  const calls = [];
  const { card, control, read, messages } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') return { ...chart, markers };
    if (message.type === recordingType + '_point') return message.sequence === 12
      ? { ...eventPoint, row: marker, previous: 11, next: 13 } : eventPoint;
    return { rows: [baseline] };
  });
  card.hass = { ...card.hass, callApi: async (...args) => { calls.push(args); return { 12: 'Private text' }; } };
  await control('Inspect')();
  await control('Charts & findings')();
  assert.match(read(), /Fault.*Change.*Private note.*×11.*Event marker.*Gap/);
  assert.deepEqual(calls, []);
  await control('Jump to marker', '@change')({ target: { value: '12' } });
  assert.equal(messages.at(-1).sequence, 12);
  assert.deepEqual(calls, [['GET', 'victron_charge_control/markers?session_id=' + completed.session_id + '&offset=12&limit=1']]);
  assert.match(read(), /Event marker Private text/);
  await control('Next row')();
  assert.equal(messages.at(-1).sequence, 13);
  assert.doesNotMatch(read(), /Private text/);
});

test('Chart export previews the same range for copy and resets prior Personal and note choices', async t => {
  const { card, control, read, browser } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') return { ...chart, end: message.end ?? chart.end };
    if (message.type === recordingType + '_point') return eventPoint;
    return { rows: [baseline] };
  });
  const requests = [];
  const copied = [];
  browser.navigator = { clipboard: { async writeText(text) { copied.push(text); } } };
  card.hass = { ...card.hass, fetchWithAuth: async (url, options) => {
    const request = JSON.parse(options.body);
    requests.push(request);
    if (request.action === 'report') return Response.json({ report: 'Range findings' });
    return Response.json({ start: request.start, end: request.end, missing_context: [], coverage: completed });
  } };
  await control('Export recording')();
  await control('Export variant', '@change')({ target: { value: 'personal' } });
  await control('Include note text', '@change')({ target: { checked: true } });
  await control('Inspect')();
  await control('Charts & findings')();
  await control('Chart cursor', '@change')({ target: { value: '500' } });
  await control('Set end')();
  await control('Export this range')();
  await control('Preview export')();
  await control('Copy report')();
  assert.deepEqual(requests[1], {
    session_id: completed.session_id, expected_rows: completed.total_rows, action: 'report',
    variant: 'support', include_notes: false, context_seconds: 0,
    start: completed.started_at, end: '2026-10-25T01:09:33.123456Z',
  });
  assert.deepEqual(copied, ['Range findings']);
  await control('Whole recording')();
  assert.doesNotMatch(read(), /Copy report|Report copied/);
});

test('A range starting between rows labels preceding decisions and missing settings or outcomes', async t => {
  const { control, read } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') return { ...chart, start: gap.timestamp };
    if (message.type === recordingType + '_point') return {
      row: null, previous: null, next: 14, decision: { ...eventPoint.decision, context: true },
      settings: null, commands: [],
    };
    return { rows: [] };
  });
  await control('Inspect')();
  await control('Charts & findings')();
  await control('Chart cursor', '@change')({ target: { value: '0' } });
  assert.match(read(), /No row recorded.*Before the selected range.*Last decision #10.*Settings unavailable.*No linked command/);
});

test('A changed recording invalidates the open chart and pending private data', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] });
  const state = structuredClone(catalog);
  let resolve;
  const { card, control, read } = await diagnostics(t, message => {
    if (message.type === recordingType) return structuredClone(state);
    if (message.type === recordingType + '_chart') return chart;
    if (message.type === recordingType + '_point') return new Promise(done => { resolve = done; });
    return { rows: [] };
  });
  const requests = [];
  card.hass = { ...card.hass, callApi: async (...args) => { requests.push(args); return {}; } };
  await control('Inspect')();
  await control('Charts & findings')();
  const pending = control('Chart cursor', '@change')({ target: { value: '800' } });
  state.recordings[0].total_rows++;
  t.mock.timers.tick(5000);
  await new Promise(setImmediate);
  resolve({ ...eventPoint, row: { ...baseline, kind: 'marker', has_note: true, data: {} } });
  await pending;
  assert.deepEqual(requests, []);
  assert.doesNotMatch(read(), /Last decision|Browse all rows/);
});

test('A delayed range response cannot replace a newer timeline or expose a request error', async t => {
  let resolve;
  const { control, read } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') {
      if (message.start) return new Promise(done => { resolve = done; });
      return chart;
    }
    if (message.type === recordingType + '_point') throw new Error('private-error');
    return { rows: [] };
  });
  await control('Inspect')();
  await control('Charts & findings')();
  await control('Chart cursor', '@change')({ target: { value: '800' } });
  assert.match(read(), /Could not load this point/);
  assert.doesNotMatch(read(), /private-error/);
  const reset = control('Whole recording');
  const pending = control('Set start')();
  await reset();
  resolve({ ...chart, findings: [finding], severity: { observation: 1 } });
  await pending;
  assert.match(read(), /Observation 0/);
  assert.doesNotMatch(read(), /Frequent SOC protection/);
});

test('Nearby gaps have separate shading and cursor warnings with zoom for dense groups', async t => {
  const time = seconds => new Date(Date.UTC(2026, 9, 25, 1, 0, seconds)).toISOString();
  const markers = [
    { kind: 'gap', sequence: 10, count: 1, gap_start: time(1), gap_end: time(3), timestamp: time(4) },
    { kind: 'gap', sequence: 14, count: 2, gap_start: time(5), gap_end: time(7), timestamp: time(8), group_end: time(11) },
  ];
  const { card, control, read, messages } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') return { ...chart, start: time(0), end: time(100), markers };
    if (message.type === recordingType + '_point') return eventPoint;
    return { rows: [] };
  });
  await control('Inspect')();
  await control('Charts & findings')();
  assert.equal(card.render().match(/class="plot-gap"/g).length, 2);
  const slide = value => control('Chart cursor', '@change')({ target: { value } });
  await slide(40);
  assert.doesNotMatch(read(), /Cursor inside a gap/);
  await slide(60);
  assert.match(read(), /Cursor inside a gap/);
  await slide(100);
  assert.match(read(), /Some gaps are grouped/);
  await control('Zoom to grouped gaps')();
  assert.equal(messages.at(-1).start, time(5));
  assert.equal(messages.at(-1).end, time(11));
});

test('Linked command truncation is visible only when transitions were omitted', async t => {
  const { control, read } = await diagnostics(t, message => {
    if (message.type === recordingType) return catalog;
    if (message.type === recordingType + '_chart') return chart;
    if (message.type === recordingType + '_point') return {
      ...eventPoint, commands: Array(100).fill(eventPoint.commands[0]), commands_truncated: message.at === chart.end,
    };
    return { rows: [] };
  });
  await control('Inspect')();
  await control('Charts & findings')();
  await control('Chart cursor', '@change')({ target: { value: '1000' } });
  assert.match(read(), /Showing 100 command transitions.*Narrow the range/);
  await control('Chart cursor', '@change')({ target: { value: '0' } });
  assert.doesNotMatch(read(), /Showing 100 command transitions/);
});

for (const [index, key] of ['blocked_charging_hours', 'blocked_discharging_hours', 'replan_hours'].entries()) {
  test(`Fast edits to ${key} preserve previous hours before HA echoes the new list`, async () => {
    const { card, prefix, states, templates } = setup();
    card.setConfig({ ...card.config, view: 'settings' });
    const id = `text.${prefix}_${key}`;
    states[id] = { state: '9, 10' };
    const writes = [];
    card.hass.callService = (domain, service, data) => new Promise((resolve, reject) => {
      assert.deepEqual([domain, service, data.entity_id], ['text', 'set_value', id]);
      writes.push({ value: data.value, resolve, reject });
    });
    const chip = hour => {
      templates.length = 0;
      card.render();
      return templates.filter(node => node.strings.join('').includes('class="hour-chip '))[index * 24 + hour];
    };
    const click = hour => binding(chip(hour), '@click')();
    click(11);
    click(12);
    assert.deepEqual(writes.map(item => item.value), ['9, 10, 11']);
    writes[0].resolve();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(writes[1].value, '9, 10, 11, 12');
    states[id] = { state: '9, 10, 11' };
    assert.match(chip(12).rendered, /hour-chip (blocked|replan)/);
    click(13);
    writes[1].reject(new Error('Rejected'));
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(writes[2].value, '9, 10, 11, 13', 'keep the later edit without replaying the rejected change');
    writes[2].resolve();
    await new Promise(resolve => setImmediate(resolve));
    click(14);
    assert.equal(writes[3].value, '9, 10, 11, 13, 14');
    states[id] = { state: 'unavailable' };
    click(15);
    writes[3].resolve();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(writes.length, 4);
  });
}

test('History keeps the mode buttons available when a sensor pair is missing', async () => {
  const { card, prefix, states, templates } = setup();
  card.setConfig({ ...card.config, view: 'history' });
  assert.match(card.render(), /Import \/ Export in kWh/);
  const buttons = templates.find(node => node.strings.join('').includes('class="cost-mode-group"'));
  const actions = buttons.values.filter((_, i) => buttons.strings[i].endsWith('@click='));
  actions[1]();
  assert.match(card.render(), /Grid energy import and export sensors are not available/);
  for (const key of ['grid_energy_cost', 'grid_energy_revenue']) states[`sensor.${prefix}_${key}`] = { state: '1' };
  card.hass.callWS = async () => ({});
  actions[0]();
  assert.match(card.render(), /Refresh statistics/);
});

test('History ignores older results and failures for the same range after a refresh', async () => {
  const { card, states, prefix, templates } = setup();
  card.setConfig({ ...card.config, view: 'history' });
  for (const key of ['grid_energy_cost', 'grid_energy_revenue']) states[`sensor.${prefix}_${key}`] = { state: '1' };
  const requests = [];
  card.hass.callWS = request => new Promise((resolve, reject) => requests.push({ ...request, resolve, reject }));
  const click = title => {
    templates.length = 0;
    card.render();
    for (const node of templates) {
      const index = node.strings.findIndex((part, i) => part.endsWith('@click=') && node.strings[i + 1].includes(title));
      if (index >= 0) return node.values[index]();
    }
    assert.fail('Missing button ' + title);
  };
  click('title="Previous');
  click('Refresh statistics');
  click('Refresh statistics');
  card.render();
  const [, slow, stale, latest] = requests;
  const start = Date.parse(latest.end_time) - 3600000;
  latest.resolve({ [latest.statistic_ids[0]]: [{ start, change: 22 }] });
  await new Promise(setImmediate);
  assert.match(card.render(), /22.00 EUR/);
  slow.resolve({ [slow.statistic_ids[0]]: [{ start, change: 11 }] });
  stale.reject(new Error('late'));
  await new Promise(setImmediate);
  assert.match(card.render(), /22.00 EUR/);
  assert.equal(requests.length, 4, 'no sum-only retry from an obsolete request');
});

for (const accepted of [true, false]) {
  test(`A ${accepted ? 'successful' : 'rejected'} hour edit keeps newer HA selections for later clicks`, async () => {
    const { card, prefix, states, templates } = setup();
    card.setConfig({ ...card.config, view: 'settings' });
    const id = `text.${prefix}_blocked_charging_hours`;
    states[id] = { state: '9' };
    const writes = [];
    card.hass.callService = (_, __, data) => new Promise((resolve, reject) => {
      writes.push({ value: data.value, resolve, reject });
    });
    const click = hour => {
      templates.length = 0;
      card.render();
      const chips = templates.filter(node => node.strings.join('').includes('class="hour-chip '));
      binding(chips[hour], '@click')();
    };
    click(10);
    states[id] = { state: accepted ? '9, 10, 13' : '9, 13' };
    click(11);
    if (accepted) writes[0].resolve();
    else writes[0].reject(new Error('Rejected'));
    await new Promise(setImmediate);
    assert.equal(writes[1].value, accepted ? '9, 10, 11, 13' : '9, 11, 13');
    writes[1].resolve();
    await new Promise(setImmediate);
    states[id] = { state: '9, 11, 13, 14' };
    click(9);
    assert.equal(writes[2].value, '11, 13, 14');
    writes[2].resolve();
  });
}
