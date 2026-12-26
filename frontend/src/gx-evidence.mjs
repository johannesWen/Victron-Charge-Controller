import { html, nothing } from 'lit';

export const GX_TARGETS = {
  ram: 'RAM grid setpoint', permanent: 'Permanent AC power', feed_in: 'Maximum feed-in',
  hold: 'Discharge hold', dc_pv: 'DC PV feed-in',
};

export const GX_CAPABILITIES = {
  ...GX_TARGETS,
  soc: 'Battery SOC', grid_power: 'Measured grid power', battery_power: 'Measured battery power',
  minimum_soc: 'Minimum SOC', active_limit: 'Active SOC limit',
  phases: 'Phase count', L1: 'Phase L1', L2: 'Phase L2', L3: 'Phase L3',
  meter_power: 'Grid meter', import: 'Import counter', export: 'Export counter',
  hub_mode: 'Hub4 mode', battery_life: 'BatteryLife', dess_mode: 'Dynamic ESS mode',
  dess_active: 'Dynamic ESS active', acquired: 'Charge control', scheduled: 'Scheduled charge',
};

export const gxState = state => ['invalid', 'inactive', 'removed', 'missing', 'stale', 'malformed'].includes(state)
  ? state : 'unavailable';

export const GX_COMMAND_STATES = ['pending', 'sent', 'confirmed', 'mismatch', 'timeout', 'failed', 'blocked'];

// Only display controller-defined messages, never arbitrary diagnostics or exception text.
const GX_MESSAGES = new Set([
  'Uncertain GX control storage', 'Incomplete GX configuration', 'GX disconnected', 'GX connection lost',
  'Waiting for schedule and release evidence', 'Waiting for permanent Idle', 'RAM target unavailable',
  'Waiting for a fresh RAM ownership check', 'Waiting for the competing RAM override to become inactive',
  'Unexpected RAM setpoint confirmed by reread', 'RAM setpoint ownership uncertain',
  'Two consecutive RAM verification failures', 'Discharge override unavailable or already owned',
  'Cannot verify ownership for discharge release', 'GX setting unavailable', 'Idle target unavailable',
  'Unsupported setting', 'Unsupported target, range or device step', 'GX authority unavailable',
  'GX target unavailable', 'Lost GX session', 'Lost GX session or target', 'GX read failed', 'GX write failed',
  'Verification mismatch', 'Verification timeout', 'Verification failed', 'Verification blocked',
  'External control', 'Unknown Hub4 mode', 'Keep batteries charged', 'Unknown BatteryLife state',
  'Dynamic ESS enabled', 'Unknown Dynamic ESS mode', 'Dynamic ESS active', 'Dynamic ESS active unknown',
  'Dynamic ESS acquired control', 'Dynamic ESS acquired control unknown', 'Scheduled charge active',
  'Scheduled charge active unknown', 'Cancelled', 'Superseded', 'Refresh not due', 'Within deadband',
  'Verification pending', 'Already matched', 'Permanent write cooldown', 'Waiting for verified feed-in',
]);

export function gxUnavailable(keys) {
  const labels = keys.filter(key => Object.hasOwn(GX_CAPABILITIES, key)).map(key => GX_CAPABILITIES[key]);
  return labels.length ? `Unavailable GX readings — ${labels.join(', ')}` : 'GX readings unavailable';
}

export function gxMessage(message) {
  if (GX_MESSAGES.has(message)) return message;
  if (typeof message !== 'string') return 'Details unavailable';
  if (message.startsWith('Unavailable GX readings: ')) {
    return gxUnavailable(message.slice('Unavailable GX readings: '.length).split(', '));
  }
  return message.split(', ').every(part => GX_MESSAGES.has(part) || /^Charge slot [0-4] (enabled|unknown)$/.test(part))
    ? message : 'Details unavailable';
}

export function gxLabel({ kind, data }) {
  if (kind === 'safety') return data.latched ? 'GX safety stop' : 'GX health';
  if (kind === 'command') return `${GX_TARGETS[data.role] ?? 'Unknown target'} · ${data.transition.replaceAll('_', ' ')}`;
  return null;
}

function gxValue(role, value, missing = 'unknown') {
  if (!Number.isFinite(value)) return missing;
  if (role === 'feed_in' && value === -1) return 'Unlimited (−1)';
  if (role === 'feed_in' && value === 0) return '0 W (zero export)';
  if (role === 'hold') return value === -1 ? 'Released (−1)' : value === 0 ? 'Held (0 W)' : `${value} W`;
  if (role === 'dc_pv') return value ? 'On (1)' : 'Off (0)';
  return `${String(value).replace('-', '−')} W`;
}

function gxHealth(data, timestamp) {
  const channel = up => up ? 'connected' : 'disconnected';
  const roles = keys => keys.filter(key => Object.hasOwn(GX_CAPABILITIES, key)).map(key => GX_CAPABILITIES[key]).join(', ') || 'None';
  return html`
    <div>Mode <strong>${data.mode}</strong> · GX ${channel(data.connected)}</div>
    <div>Hub ${channel(data.channels.hub)} · Observer ${channel(data.channels.observer)}</div>
    <div>Last communication ${timestamp(data.last_communication)}</div>
    ${data.latched ? html`<p>Stopped in ${data.previous_mode ?? 'unknown mode'} · <strong>${gxMessage(data.reason)}</strong></p>` : nothing}
    ${data.blocker ? html`<div>Blocked by ${gxMessage(data.blocker)}</div>` : nothing}
    ${data.conflict ? html`<strong>RAM override conflict</strong>` : nothing}
    <div>Guards ${data.guards_clear == null ? 'unknown' : data.guards_clear ? 'clear' : data.conflicts.map(gxMessage).join(', ')}</div>
    <div>Required inputs unavailable <strong>${roles(data.required_unavailable)}</strong></div>
    <div>Pending cleanup <strong>${roles(data.cleanup)}</strong></div>
    ${Object.entries(data.warnings).map(([role, text]) => html`<div>${GX_TARGETS[role] ?? 'Unknown target'} · ${gxMessage(text)}</div>`)}
  `;
}

export function gxEvidence(row, timestamp) {
  const { kind, data } = row;
  const { role, observed, measured, limits, device } = data;
  return html`
    <div class="section-header">${gxLabel(row)}</div>
    ${kind === 'safety' ? gxHealth(data, timestamp) : html`
      <div>${data.cleanup ? 'Cleanup · ' : ''}${data.refresh ? 'Refresh · ' : ''}${data.reason ? gxMessage(data.reason) : ''}</div>
      <div class="record-stats">
        <div>Requested <strong>${gxValue(role, data.requested)}</strong></div>
        <div>Effective <strong>${gxValue(role, data.effective)}</strong></div>
        <div>Observed <strong>${gxValue(role, observed?.value, observed ? gxState(observed.state) : 'no readback')}</strong></div>
        <div>Measured grid <strong>${gxValue('grid', measured.grid_power.value, gxState(measured.grid_power.state))}</strong></div>
        <div>Measured battery <strong>${gxValue('battery', measured.battery_power.value, gxState(measured.battery_power.state))}</strong></div>
      </div>
      ${data.transition === 'existing' ? html`<div>State at start · ${GX_COMMAND_STATES.includes(data.state) ? data.state : 'unknown'}</div>` : nothing}
      ${data.sent_at ? html`
        <div>Sent ${timestamp(data.sent_at)}</div>
        <div>Verification attempts ${data.reads} · Deadline ${timestamp(data.deadline)}</div>
      ` : nothing}
      ${observed ? html`<div>Observed ${timestamp(observed.received_at)}</div>` : nothing}
      ${data.delay_seconds == null ? nothing : html`<div>
        ${data.transition === 'confirmed' ? 'Confirmation delay' : 'Readback delay'} ${data.delay_seconds} s
      </div>`}
      ${limits ? html`
        <div>Grid limits ${gxValue('ram', limits.minimum)} to ${gxValue('ram', limits.maximum)}</div>
        <div>Maximum feed-in ${gxValue('feed_in', limits.feed_in, 'unverified')} · Deadband ${gxValue('ram', limits.deadband)}</div>
        ${limits.price_outage_limit == null ? nothing : html`<div>Price outage limit ${gxValue('feed_in', limits.price_outage_limit)}</div>`}
      ` : nothing}
      ${device && role !== 'dc_pv' ? html`
        <div>Device range ${device.minimum} to ${device.maximum} W · Step ${device.step} W</div>
      ` : nothing}
      ${data.command_id ? html`<div>Command ${data.command_id}</div>` : nothing}
      <div>Decision ${data.decision_id ?? 'unavailable'}</div>
      <p>Confirmation means a matching observation. It cannot identify the writer or establish achieved power.</p>
    `}
  `;
}
