import { html, nothing } from 'lit';

const gxRoles = {
  permanent: 'Permanent Idle', ram: 'RAM setpoint', feed_in: 'Maximum feed-in',
  hold: 'Discharge hold', dc_pv: 'DC PV feed-in', soc: 'Battery SOC',
};

export function gxLabel({ kind, data }) {
  if (kind === 'safety') return data.latched ? 'GX safety stop' : 'GX health';
  if (kind === 'command') return `${gxRoles[data.role]} · ${data.transition.replaceAll('_', ' ')}`;
  return null;
}

function gxValue(role, value, missing = 'unknown') {
  if (value == null) return missing;
  if (role === 'feed_in' && value === -1) return 'Unlimited (−1)';
  if (role === 'feed_in' && value === 0) return '0 W (zero export)';
  if (role === 'hold') return value === -1 ? 'Released (−1)' : value === 0 ? 'Held (0 W)' : `${value} W`;
  if (role === 'dc_pv') return value ? 'On (1)' : 'Off (0)';
  return `${String(value).replace('-', '−')} W`;
}

function gxHealth(data, timestamp) {
  const channel = up => up ? 'connected' : 'disconnected';
  const roles = keys => keys.map(key => gxRoles[key] ?? key).join(', ') || 'None';
  return html`
    <div>Mode <strong>${data.mode}</strong> · GX ${channel(data.connected)}</div>
    <div>Hub ${channel(data.channels.hub)} · Observer ${channel(data.channels.observer)}</div>
    <div>Last communication ${timestamp(data.last_communication)}</div>
    ${data.latched ? html`<p>Stopped in ${data.previous_mode ?? 'unknown mode'} · <strong>${data.reason}</strong></p>` : nothing}
    ${data.blocker ? html`<div>Blocked by ${data.blocker}</div>` : nothing}
    ${data.conflict ? html`<strong>RAM override conflict</strong>` : nothing}
    <div>Guards ${data.guards_clear == null ? 'unknown' : data.guards_clear ? 'clear' : data.conflicts.join(', ')}</div>
    <div>Required inputs unavailable <strong>${roles(data.required_unavailable)}</strong></div>
    <div>Pending cleanup <strong>${roles(data.cleanup)}</strong></div>
    ${Object.entries(data.warnings).map(([role, text]) => html`<div>${gxRoles[role]} · ${text}</div>`)}
  `;
}

export function gxEvidence(row, timestamp) {
  const { kind, data } = row;
  const { role, observed, measured, limits, device } = data;
  return html`
    <div class="section-header">${gxLabel(row)}</div>
    ${kind === 'safety' ? gxHealth(data, timestamp) : html`
      <div>${data.cleanup ? 'Cleanup · ' : ''}${data.refresh ? 'Refresh · ' : ''}${data.reason ?? ''}</div>
      <div class="record-stats">
        <div>Requested <strong>${gxValue(role, data.requested)}</strong></div>
        <div>Effective <strong>${gxValue(role, data.effective)}</strong></div>
        <div>Observed <strong>${gxValue(role, observed?.value, observed?.state ?? 'no readback')}</strong></div>
        <div>Measured grid <strong>${gxValue('grid', measured.grid_power.value, measured.grid_power.state)}</strong></div>
        <div>Measured battery <strong>${gxValue('battery', measured.battery_power.value, measured.battery_power.state)}</strong></div>
      </div>
      ${data.transition === 'existing' ? html`<div>State at start · ${data.state}</div>` : nothing}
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
