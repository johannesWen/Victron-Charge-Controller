import { gxLabel, gxEvidence } from './gx-evidence.mjs';
import { html, nothing } from 'lit';
import { live } from 'lit/directives/live.js';
import { RecordingChart } from './recording-chart.mjs';
import { RecordingExport } from './recording-export.mjs';
import { WebSocketPoller } from './websocket-poller.mjs';

const MARKERS = 'victron_charge_control/markers';
const RECORDING_TYPE = 'victron_charge_control/recording';

const RECORDING_ERRORS = new Map([
  ['recording_insufficient_space', 'Insufficient recording space'],
  ['recording_storage_unavailable', 'Recording storage unavailable'],
  ['recording_shutting_down', 'Controller is shutting down'],
  ['recording_not_found', 'Recording not found'],
  ['recording_already_running', 'A recording is already running'],
  ['recording_protected_limit', 'Protected recordings prevent cleanup. Unprotect a recording or raise the limits.'],
  ['recording_invalid_settings', 'Settings require configure or start'],
  ['recording_ring_required', 'Enable or enlarge the ring to cover the requested history, or set Before incident to zero.'],
  ['ring_empty', 'The ring buffer is empty'],
  ['marker_inactive', 'No active recording or enabled ring buffer'],
  ['recording_inactive', 'No active recording'],
  ['recording_start_failed', 'Could not start recording'],
]);
const FAULTS = {
  watchdog: 'Watchdog trip', disconnect: 'GX disconnect', verification: 'Repeated verification failures',
  conflict: 'Control conflict', required_sensor: 'Required sensor unavailable',
  action_changes: 'Repeated action changes', oscillation: 'Setpoint oscillation',
  feedback: 'Battery feedback unavailable', import_excess: 'Measured import above ceiling',
};
const INCIDENT_PHASE = { trigger: 'Trigger', repeat: 'Repeat', recovered: 'Recovered', early_stop: 'Stopped early' };
const PAGE_SIZE = 50;
const PROFILES = { high_detail: 'High Detail · 1 s', standard: 'Standard · 5 s', long_term: 'Long Term · 30 s' };
const PRESETS = [[15, '15 min'], [60, '1 h'], [360, '6 h'], [1440, '24 h']];

function timestamp(utc) {
  return utc ? utc.replace('T', ' ').replace(/(Z|\+00:00)$/, ' UTC') : 'Unknown';
}

function duration(seconds) {
  const values = [seconds / 3600, seconds / 60 % 60, seconds % 60];
  return values.map(value => String(Math.floor(value)).padStart(2, '0')).join(':');
}

function size(bytes) {
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 1e6) return `${(bytes / 1000).toFixed(1)} kB`;
  return `${(bytes / 1e6).toFixed(1)} MB`;
}

function losses(row) {
  return html`
    <div>Dropped samples <strong>${row.dropped_samples}</strong></div>
    <div>Dropped events <strong>${row.dropped_events}</strong></div>
    ${row.unknown_loss ? html`<strong>Unknown loss</strong>` : nothing}
  `;
}

function reading([key, item]) {
  const name = key.replaceAll('_', ' ').replace(/\b(soc|gx|pv|ess)\b/g, match => match.toUpperCase());
  const value = item.value == null ? item.state
    : `${item.value}${item.unit ? ' ' + item.unit : ''}${item.state === 'valid' ? '' : ' · ' + item.state}`;
  return html`
    <details>
      <summary><span>${name[0].toUpperCase() + name.slice(1)}</span> <strong>${value}</strong></summary>
      <div>${item.source} · ${item.state} · Age ${item.age_seconds == null ? 'unknown' : item.age_seconds + ' s'}</div>
      <div>Reported ${timestamp(item.reported_at)}</div>
      <div>Received ${timestamp(item.received_at)}</div>
    </details>
  `;
}

const TERM_LABELS = {
  setting_w: 'Base power', pv_charge_w: 'PV charge', surplus_w: 'Solar surplus',
  grid_consumer_w: 'Grid Consumer', battery_feedback_w: 'Battery feedback',
  site_load_w: 'Site load', meter_fallback_w: 'Meter fallback', limits_w: 'Limits',
  sell_ct_per_kwh: 'Sell', buy_ct_per_kwh: 'Buy',
  buy_eur_per_kwh: 'Buy', sell_eur_per_kwh: 'Sell',
  target_setpoint_w: 'Target Setpoint', desired_action: 'Desired Action',
  confirmed_action: 'After confirmation', provisional_action: 'Provisional action',
  previous_latches: 'Previous SOC latches', latches: 'SOC latches',
};
const REASONS = {
  solar_only: 'Solar only · The Min SOC latch removes battery discharge while surplus can still be exported.',
  min_soc: 'Min SOC protection blocks discharge.',
  max_soc: 'Max SOC protection blocks charging until SOC falls below the release threshold.',
  grid_meter_unavailable: 'Grid meter unavailable · Grid charging paused.',
  import_limit_reached: 'Import ceiling reached · Grid charging paused.',
  awaiting_confirmation: 'Awaiting confirmation before changing the published action.',
  sell_price_unavailable: 'Sell price unavailable · No new feed-in limit requested.',
  battery_feedback: 'Battery feedback replaces solar and Grid Consumer adjustments.',
  feedback_unavailable: 'Battery feedback unavailable · Using fallback control.',
};

function fieldName(key) {
  const name = key.replace(/_(w|kw|pct|ct_per_kwh|eur_per_kwh)$/, '')
    .replaceAll('_', ' ').replace(/\b(soc|gx|pv|dc)\b/g, match => match.toUpperCase());
  return TERM_LABELS[key] ?? name[0].toUpperCase() + name.slice(1);
}

function fieldValue(key, value) {
  if (value == null) return 'Unavailable';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'object') {
    if (Array.isArray(value) && !value.length) return 'None';
    if (!Array.isArray(value)) return fields(value);
    if (value.every(item => typeof item !== 'object')) return value.join(' · ') + (key.endsWith('_w') ? ' W' : '');
    return html`<details><summary>${value.length} intervals</summary>
      ${value.map(item => html`<div>${fieldValue('', item)}</div>`)}</details>`;
  }
  if (key.endsWith('_ct_per_kwh') || key.endsWith('price_threshold')) return value + ' ct/kWh';
  if (key.endsWith('_eur_per_kwh')) return value + ' EUR/kWh';
  if (key.endsWith('_kw')) return value + ' kW';
  if (key.endsWith('_w') || /_(power|setpoint|feed_in|deadband)$/.test(key)) return value + ' W';
  if (key.endsWith('_seconds')) return value + ' s';
  if (/(^soc$|_soc$|_pct$|hysteresis$|_share$|_offset$|recovery_target$)/.test(key)) return value + '%';
  return value;
}

function fields(data) {
  return html`<div class="record-stats">${Object.entries(data).map(([key, value]) => html`
    <div><span>${fieldName(key)}</span> <strong>${fieldValue(key, value)}</strong></div>`)}</div>`;
}

function settingsEvidence({ origin, revision, values, changes = {} }) {
  return html`
    <strong>Settings · ${origin}</strong>
    ${Object.entries(changes).map(([key, change]) => html`
      <div>${fieldName(key)} ${fieldValue(key, change.old)} → ${fieldValue(key, change.new)}</div>`)}
    <details><summary>Revision ${revision}</summary>${fields(values)}</details>
  `;
}

function decisionEvidence(page, index) {
  const command = page.rows[index].kind === 'command';
  let decision;
  if (command) {
    const id = page.rows[index].data.decision_id;
    if (!id) return nothing;
    decision = page.rows.find(row => row.kind === 'decision' && row.data.decision_id === id)
      ?? page.linked_decisions?.[id];
    if (!decision) return html`<p>Linked decision unavailable for this command.</p>`;
  } else {
    decision = page.rows.slice(0, index + 1).findLast(row => row.kind === 'decision') ?? page.preceding_decision;
    if (!decision) return html`<p>No decision recorded at or before this point.</p>`;
  }
  const revision = decision.data.revision;
  const settings = page.rows.find(row => row.kind === 'settings' && row.data.revision === revision)?.data
    ?? page.revisions?.[revision];
  return decisionSummary(decision, settings, command);
}

function decisionSummary(decision, settings, command) {
  const { decision_id, revision, reasons = [], calculation, desired_action, dispatch, provisional_action,
    confirmed_action, target_setpoint_w, unconstrained_w, demand, previous_latches, latches, ...inputs } = decision.data;
  return html`
    <div class="section-header">${command ? 'Linked decision' : 'Last decision'} <span>#${decision.sequence}</span></div>
    <div>${timestamp(decision.timestamp)} · Local UTC${decision.local_offset}</div>
    ${fields({ desired_action, dispatch: dispatch ?? 'None', target_setpoint_w })}
    ${reasons.map(reason => html`<div>${REASONS[reason] ?? fieldName(reason)}</div>`)}
    <details><summary>Demand and SOC protection</summary>
      ${fields({ provisional_action, confirmed_action, demand, previous_latches, latches })}
    </details>
    <details><summary>Setpoint calculation</summary>
      ${calculation ? fields({ ...calculation, unconstrained_w, target_setpoint_w }) : 'Calculation unavailable'}
    </details>
    <details><summary>Decision inputs and timers</summary>${fields(inputs)}</details>
    ${settings ? html`<details><summary>Settings at decision</summary>
      ${fields(settings.values)}<div>Revision ${revision} · ${settings.origin}</div></details>`
      : html`<p>Settings unavailable for this decision.</p>`}
    <div>Decision ${decision_id}</div>
  `;
}

function evidence({ kind, data, has_note }, note) {
  if (kind === 'incident') return html`
    <strong>${FAULTS[data.fault]} · ${INCIDENT_PHASE[data.phase]} · Rules v${data.version}</strong>
  `;
  if (kind === 'marker') return html`<strong>Event marker</strong>
    ${has_note ? html`<p class="record-note">${note ?? 'Private note unavailable.'}</p>` : nothing}`;
  if (kind === 'decision') return nothing;
  if (kind === 'settings') return settingsEvidence(data);
  if (kind === 'command' || kind === 'safety') return gxEvidence({ kind, data }, timestamp);
  if (kind === 'gap') return html`
    ${data.reason === 'cooldown' ? 'No samples · Same-fault cooldown' : nothing}
    ${data.reason === 'restart' ? 'Home Assistant restart or reload' : nothing}
    <strong>Gap from ${data.from_seconds} s to ${data.to_seconds} s</strong>
    ${losses(data)}
  `;
  return Object.entries(data).map(reading);
}

function pointEvidence({ row, decision, settings, commands, commands_truncated }, note) {
  return html`
    ${row ? html`
      <div class="section-header">Recorded row #${row.sequence} <span>${gxLabel(row) ?? row.kind}</span></div>
      <div>${timestamp(row.timestamp)} · Local UTC${row.local_offset}</div>
    ` : html`<p>No row recorded at or before this time in the selected range.</p>`}
    ${decision?.context ? html`<p>Before the selected range</p>` : nothing}
    ${decision ? decisionSummary(decision, settings?.data, row?.kind === 'command')
      : html`<p>Decision unavailable for this point.</p>`}
    ${commands.length ? html`
      <div class="section-header">GX commands in range</div>
      ${commands_truncated ? html`<p>Showing ${commands.length} command transitions. Narrow the range to see omitted transitions.</p>` : nothing}
      ${commands.map(item => html`
        <div>#${item.sequence} · ${timestamp(item.timestamp)}</div>
        ${gxEvidence(item, timestamp)}
      `)}
    ` : html`<p>No linked command recorded in this range.</p>`}
    ${row && row.kind !== 'command' ? evidence(row, note) : nothing}
  `;
}

function incidents(session) {
  if (!session.incidents?.length) return nothing;
  const sampled = session.sampling_seconds ?? session.elapsed_seconds ?? session.duration_seconds;
  const offset = event => (Date.parse(event.timestamp) - Date.parse(session.started_at)) / 1000;
  const groups = session.incidents.filter(event => event.phase === 'trigger');
  return html`
    <strong>${session.automatic ? 'Automatic' : 'Manual'} · ${FAULTS[groups[0].fault]}</strong>
    ${session.early_stop ? html`<p>Post-event capture stopped early</p>` : nothing}
    ${session.coverage_limited ? html`<p>Post-event coverage limited by the recording deadline.</p>` : nothing}
    <details>
      <summary>Incident timeline · ${session.incidents.length} events</summary>
      ${groups.map(event => {
        const after = Math.min(event.requested_after_seconds, Math.max(0, sampled - offset(event)));
        return html`
          <strong>${FAULTS[event.fault]} · Rules v${event.version}</strong>
          <div>Before ${duration(event.before_seconds)} of ${duration(event.requested_before_seconds)}</div>
          <div>After ${duration(after)} of ${duration(event.requested_after_seconds)}</div>
          ${session.incidents.filter(item => item.incident_id === event.incident_id).map(item => html`
            <div>${timestamp(item.timestamp)} · ${INCIDENT_PHASE[item.phase]}
              ${offset(item) > sampled + .001 ? ' · No samples' : nothing}</div>`)}
        `;
      })}
      ${session.timeline_limited ? html`<p>Timeline limited · Additional events may be missing.</p>` : nothing}
    </details>
  `;
}

function counts(row) {
  return html`
    <div>Samples <strong>${row.samples} / ${row.expected_samples}</strong></div>
    ${row.expected_samples ? html`<div>Complete <strong>${(100 * row.samples / row.expected_samples).toFixed(1)}%</strong></div>` : nothing}
    ${losses(row)}
  `;
}

export class DiagnosticsView {
  constructor(callWS, callApi, requestUpdate, connection, fetchWithAuth, folds = {}) {
    this.folds = folds;
    this.exports = new RecordingExport(fetchWithAuth, requestUpdate);
    this.callApi = callApi;
    this.callWS = callWS;
    this.requestUpdate = requestUpdate;
    this.poller = new WebSocketPoller(
      () => callWS({ type: RECORDING_TYPE, action: 'status' }),
      state => {
        if (!state) {
          this.pending = null;
          this.deleting = null;
        }
        if (!this.pending) this.setState(state);
        requestUpdate();
      }, 5000, { expirePending: true },
    );
    this.poller.setActive(true, connection);
  }

  stop() {
    this.detail = null;
    this.exports.sync(null);
    this.poller.stop();
  }

  setState(state) {
    this.exports.sync(state?.recordings);
    if (this.detail && !state?.recordings.some(session =>
      session.session_id === this.detail.id && session.total_rows === this.detail.rows)) this.detail = null;
    if (!state?.settings.ring_enabled) this.lookback = '';
    if (this.state?.settings.ring_enabled !== state?.settings.ring_enabled
      || this.state?.status.active !== state?.status.active
      || (state?.status.active && this.state?.status.session_id !== state.status.session_id)) {
      this.note = '';
    }
    this.state = state;
  }

  async command(action, fields = {}) {
    if (action === 'start' && this.invalidDuration != null) return;
    if (fields.duration_minutes != null) this.invalidDuration = null;
    // Editing the duration fires change just before a click on Start.
    if (this.pending?.action === 'configure' && action === 'start') {
      this.pending.start = true;
      this.requestUpdate();
      return;
    }
    if (this.pending || !this.state) return;
    this.error = null;
    const pending = this.pending = { action };
    this.requestUpdate();
    try {
      const type = ['protect', 'unprotect', 'delete'].includes(action) ? RECORDING_TYPE + '_manage' : RECORDING_TYPE;
      const result = action === 'mark' && fields.comment
        ? await this.callApi('POST', MARKERS, fields)
        : await this.callWS({ type, action, ...fields });
      if (this.pending !== pending) return;
      this.setState(result);
      if (action === 'mark') this.note = '';
    } catch (error) {
      if (this.pending !== pending) return;
      this.error = RECORDING_ERRORS.get(error?.code) ?? 'Recording request failed.';
    }
    this.pending = null;
    this.requestUpdate();
    if (pending.start && !this.error && this.poller.active && !this.state.status.active) {
      await this.command('start');
    } else {
      this.poller.refresh();
    }
  }

  duration(duration_minutes) {
    return html`
      <label>Duration in minutes
        <input type="number" inputmode="numeric" min="15" max="1440"
          .value=${this.invalidDuration ?? String(duration_minutes)} ?disabled=${!!this.pending}
          @change=${event => {
            const minutes = Number(event.target.value);
            if (Number.isInteger(minutes) && minutes >= 15 && minutes <= 1440) {
              event.target.value = duration_minutes;
              return this.command('configure', { duration_minutes: minutes });
            }
            this.invalidDuration = event.target.value;
            this.requestUpdate();
          }}>
      </label>
      <div class="record-presets">
        ${PRESETS.map(([minutes, label]) => html`
          <button aria-pressed=${duration_minutes === minutes} ?disabled=${!!this.pending}
            @click=${() => this.command('configure', { duration_minutes: minutes })}>${label}</button>`)}
      </div>
    `;
  }

  profile(profile) {
    return html`
      <label>Measurement profile
        <select .value=${live(profile)} ?disabled=${!!this.pending}
          @change=${event => this.command('configure', { profile: event.target.value })}>
          ${Object.entries(PROFILES).map(([key, label]) => html`
            <option value=${key} ?selected=${key === profile}>${label}</option>`)}
        </select>
      </label>
    `;
  }

  active(status) {
    return html`
      <div class="record-heading">
        <ha-icon icon="mdi:record-circle" class="record-live"></ha-icon>Recording
        <span>${PROFILES[status.profile]}</span>
      </div>
      <progress aria-label="Recording progress" value=${status.elapsed_seconds}
        max=${status.elapsed_seconds + status.remaining_seconds}></progress>
      <div class="record-stats">
        <div>Elapsed <strong>${duration(status.elapsed_seconds)}</strong></div>
        <div>Remaining <strong>${duration(status.remaining_seconds)}</strong></div>
        <div>Size <strong>${size(status.size_bytes)}</strong></div>
        ${counts(status)}
      </div>
      ${incidents(status)}
      <button class="record-action" ?disabled=${!!this.pending}
        @click=${() => this.command('stop')}><ha-icon icon="mdi:stop"></ha-icon>Stop & Save</button>
    `;
  }

  idle(settings) {
    return html`
      <div class="record-heading">
        <ha-icon icon="mdi:timer-outline"></ha-icon>Timed recording <span>Idle</span>
      </div>
      ${this.duration(settings.duration_minutes)}
      ${this.profile(settings.profile)}
      <button class="record-action" ?disabled=${this.invalidDuration != null || this.pending?.action === 'start' || this.pending?.start}
        @click=${() => this.command('start')}><ha-icon icon="mdi:record-circle-outline"></ha-icon>Start recording</button>
    `;
  }

  notes(id, offset, limit) {
    const path = `${MARKERS}?session_id=${encodeURIComponent(id)}&offset=${offset}&limit=${limit}`;
    return this.callApi('GET', path).catch(() => null);
  }

  async inspect(id, offset = 0) {
    if (this.detail?.chart) this.exports.close(this.detail.id);
    const rows = this.state.recordings.find(session => session.session_id === id)?.total_rows;
    const detail = this.detail = { id, rows, offset, index: 0 };
    this.requestUpdate();
    try {
      detail.page = await this.callWS({ type: RECORDING_TYPE + '_details', session_id: id, offset, limit: PAGE_SIZE });
      if (this.detail === detail && detail.page.rows.some(row => row.has_note)) {
        detail.notes = await this.notes(id, offset, PAGE_SIZE);
      }
    } catch {
      detail.error = true;
    }
    this.requestUpdate();
  }

  pages(total, { id, offset, page }) {
    const current = Math.floor(offset / PAGE_SIZE) + 1;
    const max = Math.ceil(total / PAGE_SIZE);
    if (max <= 1) return nothing;
    return html`
      <div class="record-pages">
        <button aria-label="Previous page" ?disabled=${!offset}
          @click=${() => this.inspect(id, offset - PAGE_SIZE)}>‹</button>
        <label>Page
          <input type="number" inputmode="numeric" min="1" max=${max} aria-label="Page number"
            .value=${String(current)} @change=${event => {
              const value = Number(event.target.value);
              if (Number.isInteger(value) && value >= 1 && value <= max) {
                return this.inspect(id, (value - 1) * PAGE_SIZE);
              }
              event.target.value = current;
            }}>
          of ${max}
        </label>
        <button aria-label="Next page" ?disabled=${page.next_offset == null}
          @click=${() => this.inspect(id, page.next_offset)}>›</button>
      </div>
    `;
  }

  details(total, detail) {
    const { page, index, error } = detail;
    if (error) return html`<p role="alert">Could not load this recording.</p>`;
    if (!page) return html`<p>Loading readings…</p>`;
    const row = page.rows[index];
    if (!row) return html`<p>No readings available.</p>`;
    return html`
      ${this.pages(total, detail)}
      <label>Recorded row
        <select @change=${event => {
          this.detail.index = Number(event.target.value);
          this.requestUpdate();
        }}>
          ${page.rows.map((item, i) => html`
            <option value=${i} ?selected=${index === i}>#${item.sequence} · ${gxLabel(item) ?? item.kind} · +${item.elapsed_seconds} s</option>`)}
        </select>
      </label>
      ${row.context ? html`<p>Context from before the recording window</p>` : nothing}
      <p>${timestamp(row.timestamp)} · Local UTC${row.local_offset}</p>
      ${decisionEvidence(page, index)}
      ${evidence(row, detail.notes?.[row.sequence])}
    `;
  }

  history({ ring_enabled, ring_minutes }, status) {
    const minutes = Number(this.lookback);
    const invalid = this.lookback === null
      || (this.lookback && (!Number.isInteger(minutes) || minutes < 1 || minutes > 60));
    return html`
      <p>Memory only · 32 MB</p>
      <label>Buffer duration
        <select .value=${live(String(ring_minutes))} ?disabled=${!!this.pending}
          @change=${event => this.command('configure', { ring_minutes: Number(event.target.value) })}>
          ${[5, 15, 30, 60].map(value => html`
            <option value=${value} ?selected=${value === ring_minutes}>${value} min</option>`)}
        </select>
      </label>
      <button ?disabled=${!!this.pending} @click=${() => this.command('configure', { ring_enabled: !ring_enabled })}>
        ${ring_enabled ? 'Disable and clear ring buffer' : 'Enable ring buffer'}
      </button>
      ${ring_enabled ? html`
        <p>${duration(status.ring_coverage_seconds)} available of ${ring_minutes} min
          ${status.ring_memory_limited ? ' · Limited by 32 MB budget' : nothing}</p>
        <label>Lookback in minutes
          <input type="number" inputmode="numeric" min="1" max="60" placeholder="All" .value=${live(this.lookback ?? '')} ?disabled=${!!this.pending}
            @input=${event => {
              // Browsers also report an empty string while editing an incomplete number.
              this.lookback = event.target.validity?.badInput ? null : event.target.value;
              this.requestUpdate();
            }}>
        </label>
        ${invalid ? html`<p role="alert">Choose 1 to 60 whole minutes or leave blank for all history.</p>` : nothing}
        <button class="record-action" ?disabled=${!!this.pending || invalid}
          @click=${() => !invalid && this.command('save', minutes ? { lookback_minutes: minutes } : {})}>Save Recent History</button>
      ` : nothing}
    `;
  }

  marker() {
    return html`
      <label>Private note (optional)
        <input type="text" maxlength="500" autocomplete="off" ?disabled=${!!this.pending}
          .value=${live(this.note ?? '')} @input=${event => { this.note = event.target.value; }}>
      </label>
      <p>Do not enter credentials or identifiers.</p>
      <button class="record-action record-marker" ?disabled=${!!this.pending}
        @click=${() => this.command('mark', this.note ? { comment: this.note } : {})}>Mark Event</button>
    `;
  }

  numberOption(settings, key, label, min, max) {
    return html`
      <label>${label} (${min}–${max})
        <input type="number" inputmode="numeric" min=${min} max=${max}
          .value=${String(settings[key])} ?disabled=${!!this.pending}
          @change=${event => {
            const value = event.target.value === '' ? NaN : Number(event.target.value);
            event.target.value = settings[key];
            if (Number.isInteger(value) && value >= min && value <= max) {
              return this.command('configure', { [key]: value });
            }
            this.error = `Choose a whole number from ${min} to ${max} for ${label}.`;
            this.requestUpdate();
          }}>
      </label>
    `;
  }

  automatic(settings) {
    const { automatic_enabled: armed, before_minutes: before, ring_minutes, ring_enabled } = settings;
    if (armed == null) return nothing;
    const needsRing = before > 0 && (!ring_enabled || ring_minutes < before);
    const minutes = [5, 15, 30, 60].find(n => n >= before);
    const options = needsRing ? { ring_enabled: true, ring_minutes: minutes } : {};
    const label = armed ? 'Disarm automatic recording' : needsRing
      ? `Enable ${minutes} min ring and arm` : 'Arm automatic recording';
    return html`
      <details class="fold" data-fold="automatic" ?open=${this.folds.automatic}>
        <summary><ha-icon icon="mdi:lightning-bolt-outline"></ha-icon>Automatic recording
          <span>${armed ? 'Armed' : 'Off'}</span>
        </summary>
        <p>Changes apply to all cards. Use zero minutes before an incident to record without a ring.</p>
        ${this.numberOption(settings, 'before_minutes', 'Before incident (min)', 0, 60)}
        ${this.numberOption(settings, 'after_minutes', 'After incident (min)', 0, 30)}
        ${this.numberOption(settings, 'cooldown_minutes', 'Same-fault cooldown (min)', 1, 1440)}
        ${needsRing ? html`<p>Arming will enable a ${minutes} min ring in memory (up to 32 MB).</p>` : nothing}
        <button class="record-action" ?disabled=${!!this.pending}
          @click=${() => this.command('configure', { automatic_enabled: !armed, ...options })}>${label}</button>
        <strong>Triggers · Rules v1</strong>
        ${Object.entries(FAULTS).map(([fault, name]) => {
          const key = 'trigger_' + fault;
          return html`<label>${name}
            <button role="switch" aria-label=${name} aria-checked=${settings[key]} aria-pressed=${settings[key]}
              ?disabled=${!!this.pending} @click=${() => this.command('configure', { [key]: !settings[key] })}>
              ${settings[key] ? 'On' : 'Off'}</button>
          </label>`;
        })}
      </details>
    `;
  }

  retention(settings) {
    return html`
      <details class="fold" data-fold="storage" ?open=${this.folds.storage}>
        <summary><ha-icon icon="mdi:database-outline"></ha-icon>Recording storage limits
          <span>${settings.storage_limit_mb} MB</span>
        </summary>
        <p>Changes apply to all cards immediately and can delete older unprotected recordings.</p>
        ${[
          ['retention_days', 'Retention days', 1, 30],
          ['storage_limit_mb', 'Storage limit (MB)', 100, 2000],
          ['recording_limit', 'Recording limit', 1, 100],
        ].map(option => this.numberOption(settings, ...option))}
      </details>
    `;
  }

  management({ session_id, protected: protectedRecording }) {
    const confirm = this.deleting === session_id;
    const setConfirm = value => {
      this.deleting = value;
      this.requestUpdate();
    };
    const button = (label, handler) => html`
      <button ?disabled=${!!this.pending} @click=${handler}>${label}</button>`;
    return html`
      <div class="record-presets">
        ${button(protectedRecording ? 'Unprotect' : 'Protect Recording',
          () => this.command(protectedRecording ? 'unprotect' : 'protect', { session_id }))}
        ${confirm ? html`
          <span>Permanently delete this recording?</span>
          ${button('Confirm deletion', () => {
            setConfirm(null);
            return this.command('delete', { session_id, confirm: true });
          })}
          ${button('Cancel deletion', () => setConfirm(null))}
        ` : button('Delete recording', () => setConfirm(session_id))}
      </div>
    `;
  }

  inspector(session, detail) {
    return html`
      <button class="record-action" @click=${() => {
        if (detail.chart) {
          this.exports.close(session.session_id);
          detail.chart = null;
          this.requestUpdate();
          return;
        }
        const chart = new RecordingChart(session.session_id, this.callWS, this.requestUpdate, this.exports,
          sequence => this.detail?.chart === chart && this.notes(session.session_id, sequence, 1));
        detail.chart = chart;
        return detail.chart.load();
      }}>${detail.chart ? 'Browse all rows' : 'Charts & findings'}</button>
      ${detail.chart ? detail.chart.render(session, counts, timestamp, pointEvidence) : this.details(session.total_rows, detail)}
    `;
  }

  saved(session) {
    const open = this.detail?.id === session.session_id;
    const reasons = { ring: session.truncated ? 'Recent history · Truncated' : 'Recent history', completed: 'Completed', stopped: 'Stopped early', interrupted: 'Interrupted · Partial', error: 'Recording error' };
    return html`
      <article>
        <div class="record-title">
          <strong>${timestamp(session.started_at)}</strong>
          <button aria-expanded=${open} @click=${() => {
            if (!open) return this.inspect(session.session_id);
            if (this.detail.chart) this.exports.close(session.session_id);
            this.detail = null;
            this.requestUpdate();
          }}>${open ? 'Close' : 'Inspect'}</button>
        </div>
        <div>${reasons[session.reason]} · ${duration(session.duration_seconds)} · ${size(session.size_bytes)}</div>
        ${session.ended_at ? html`<div>Until ${timestamp(session.ended_at)}</div>` : nothing}
        <div>${PROFILES[session.profile]} · ${session.protected ? 'Protected' : 'Unprotected'}</div>
        ${incidents(session)}
        ${this.management(session)}
        ${open && this.detail.chart ? nothing : this.exports.render(session, counts, timestamp)}
        <div class="record-stats">${counts(session)}</div>
        ${open ? this.inspector(session, this.detail) : nothing}
      </article>
    `;
  }

  render() {
    if (!this.state) return html`<p>Recording status unavailable</p>`;
    const { status, settings, recordings } = this.state;
    const { last_error, last_error_code } = status;
    const message = this.invalidDuration != null ? 'Choose a whole number of minutes from 15 to 1440.'
      : this.error || RECORDING_ERRORS.get(last_error_code) || ((last_error_code || last_error) && 'Recording failed.');
    return html`
      <section class="recording">
        <div class="record-panel">
          ${status.active ? this.active(status) : this.idle(settings)}
          ${status.active || settings.ring_enabled ? this.marker() : nothing}
        </div>
        ${message ? html`<p role="alert">${message}</p>` : nothing}
        <details class="fold" data-fold="recent" ?open=${this.folds.recent}>
          <summary><ha-icon icon="mdi:history"></ha-icon>Recent history
            <span>${settings.ring_enabled ? duration(status.ring_coverage_seconds) : 'Off'}</span>
          </summary>
          ${this.history(settings, status)}
        </details>
        <details class="fold" data-fold="saved" ?open=${this.folds.saved}>
          <summary><ha-icon icon="mdi:folder-outline"></ha-icon>Saved recordings
            <span>${recordings.length} · ${size(status.storage_bytes)}</span>
          </summary>
          ${recordings.length ? recordings.map(session => this.saved(session))
            : html`<p>No saved recordings</p>`}
        </details>
        ${this.automatic(settings)}
        ${this.retention(settings)}
      </section>
    `;
  }
}
