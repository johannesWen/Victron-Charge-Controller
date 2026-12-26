import { gxLabel, gxEvidence } from './gx-evidence.mjs';
import { html, nothing } from 'lit';
import { live } from 'lit/directives/live.js';
import { WebSocketPoller } from './websocket-poller.mjs';

const RECORDING_TYPE = 'victron_charge_control/recording';

const RECORDING_ERRORS = new Map([
  ['recording_insufficient_space', 'Insufficient recording space'],
  ['recording_storage_unavailable', 'Recording storage unavailable'],
  ['recording_shutting_down', 'Controller is shutting down'],
  ['recording_not_found', 'Recording not found'],
  ['recording_already_running', 'A recording is already running'],
  ['recording_protected_limit', 'Protected recordings prevent cleanup. Unprotect a recording or raise the limits.'],
  ['recording_invalid_settings', 'Settings require configure or start'],
  ['recording_inactive', 'No active recording'],
  ['recording_start_failed', 'Could not start recording'],
]);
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

function evidence({ kind, data }) {
  if (kind === 'command' || kind === 'safety') return gxEvidence({ kind, data }, timestamp);
  if (kind === 'gap') return html`
    ${data.reason === 'restart' ? 'Home Assistant restart or reload' : nothing}
    <strong>Gap from ${data.from_seconds} s to ${data.to_seconds} s</strong>
    ${losses(data)}
  `;
  return Object.entries(data).map(reading);
}

function counts(row) {
  return html`
    <div>Samples <strong>${row.samples} / ${row.expected_samples}</strong></div>
    ${row.expected_samples ? html`<div>Complete <strong>${(100 * row.samples / row.expected_samples).toFixed(1)}%</strong></div>` : nothing}
    ${losses(row)}
  `;
}

export class DiagnosticsView {
  constructor(callWS, requestUpdate, connection) {
    this.callWS = callWS;
    this.requestUpdate = requestUpdate;
    this.poller = new WebSocketPoller(
      () => callWS({ type: RECORDING_TYPE, action: 'status' }),
      state => {
        if (!state) {
          this.pending = null;
          this.deleting = null;
        }
        if (!state?.recordings.some(session => session.session_id === this.detail?.id)) this.detail = null;
        if (!this.pending) this.state = state;
        requestUpdate();
      }, 5000, { expirePending: true },
    );
    this.poller.setActive(true, connection);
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
      const result = await this.callWS({ type, action, ...fields });
      if (this.pending !== pending) return;
      this.state = result;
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
      <div class="section-header">Recording <span>${PROFILES[status.profile]}</span></div>
      <div class="record-stats">
        <div>Elapsed <strong>${duration(status.elapsed_seconds)}</strong></div>
        <div>Remaining <strong>${duration(status.remaining_seconds)}</strong></div>
        <div>Size <strong>${size(status.size_bytes)}</strong></div>
        ${counts(status)}
      </div>
      <button class="record-action" ?disabled=${!!this.pending}
        @click=${() => this.command('stop')}>Stop & Save</button>
    `;
  }

  idle(settings) {
    return html`
      <div class="section-header">Timed recording · Idle</div>
      ${this.duration(settings.duration_minutes)}
      ${this.profile(settings.profile)}
      <button class="record-action" ?disabled=${this.invalidDuration != null || this.pending?.action === 'start' || this.pending?.start}
        @click=${() => this.command('start')}>Start recording</button>
    `;
  }

  async inspect(id, offset = 0) {
    const detail = this.detail = { id, offset, index: 0 };
    this.requestUpdate();
    try {
      detail.page = await this.callWS({ type: RECORDING_TYPE + '_details', session_id: id, offset, limit: PAGE_SIZE });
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
      <p>${timestamp(row.timestamp)} · Local UTC${row.local_offset}</p>
      ${evidence(row)}
    `;
  }

  retention(settings) {
    return html`
      <details>
        <summary>Recording storage limits</summary>
        <p>Changes apply to all cards immediately and can delete older unprotected recordings.</p>
        ${[
          ['retention_days', 'Retention days', 1, 30],
          ['storage_limit_mb', 'Storage limit (MB)', 100, 2000],
          ['recording_limit', 'Recording limit', 1, 100],
        ].map(([key, label, min, max]) => html`
          <label>${label} (${min}–${max})
            <input type="number" inputmode="numeric" min=${min} max=${max}
              .value=${String(settings[key])} ?disabled=${!!this.pending}
              @change=${event => {
                const value = Number(event.target.value);
                event.target.value = settings[key];
                if (Number.isInteger(value) && value >= min && value <= max) {
                  return this.command('configure', { [key]: value });
                }
                this.error = `Choose a whole number from ${min} to ${max} for ${label}.`;
                this.requestUpdate();
              }}>
          </label>
        `)}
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

  saved(session) {
    const open = this.detail?.id === session.session_id;
    const reasons = { completed: 'Completed', stopped: 'Stopped early', interrupted: 'Interrupted · Partial', error: 'Recording error' };
    return html`
      <article>
        <div class="record-title">
          <strong>${timestamp(session.started_at)}</strong>
          <button aria-expanded=${open} @click=${() => {
            if (!open) return this.inspect(session.session_id);
            this.detail = null;
            this.requestUpdate();
          }}>${open ? 'Close' : 'Inspect'}</button>
        </div>
        <div>${reasons[session.reason]} · ${duration(session.duration_seconds)} · ${size(session.size_bytes)}</div>
        <div>${PROFILES[session.profile]} · ${session.protected ? 'Protected' : 'Unprotected'}</div>
        ${this.management(session)}
        <div class="record-stats">${counts(session)}</div>
        ${open ? this.details(session.total_rows, this.detail) : nothing}
      </article>
    `;
  }

  render() {
    if (!this.state) return html`<p>Recording status unavailable</p>`;
    const { last_error, last_error_code } = this.state.status;
    const message = this.invalidDuration != null ? 'Choose a whole number of minutes from 15 to 1440.'
      : this.error || RECORDING_ERRORS.get(last_error_code) || ((last_error_code || last_error) && 'Recording failed.');
    return html`
      <section class="recording section">
        ${this.state.status.active ? this.active(this.state.status) : this.idle(this.state.settings)}
        ${message ? html`<p role="alert">${message}</p>` : nothing}
        ${this.retention(this.state.settings)}
        <div class="section-header">Saved recordings <span>${size(this.state.status.storage_bytes)} used</span></div>
        ${this.state.recordings.length ? this.state.recordings.map(session => this.saved(session))
          : html`<span>No saved recordings</span>`}
      </section>
    `;
  }
}
