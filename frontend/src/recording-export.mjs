import { html, nothing } from 'lit';
import { live } from 'lit/directives/live.js';

const EXPORT_ERRORS = new Map([
  [400, 'Check the start and end times. Use Z or an explicit UTC offset.'],
  [401, 'Sign in as an active administrator.'],
  [403, 'An active administrator is required.'],
  [404, 'Recording no longer available.'],
  [409, 'Unsupported recording format. Only the unfiltered Personal original is available.'],
  [412, 'The recording has changed. Preview the updated recording before sharing.'],
  [429, 'Another export is in progress. Try again shortly.'],
  [507, 'Insufficient storage for the ZIP. Try a shorter interval.'],
]);

function saveArchive(blob, variant) {
  const link = window.document.createElement('a');
  link.href = window.URL.createObjectURL(blob);
  link.download = `victron-${variant}.zip`;
  try {
    link.click();
  } finally {
    window.URL.revokeObjectURL(link.href);
  }
}

export class RecordingExport {
  constructor(fetchWithAuth, update) {
    this.fetchWithAuth = fetchWithAuth;
    this.update = update;
  }

  sync(catalog) {
    if (!catalog?.some(item => item.session_id === this.form?.session_id && item.total_rows === this.form.rows)) {
      this.form = null;
    }
  }

  edit(name, value) {
    this.form[name] = value;
    if (name === 'variant') this.form.include_notes = false;
    this.form.preview = this.form.message = this.form.error = this.form.report = null;
    this.update();
  }

  async submit(action) {
    const form = this.form;
    if (!form || form.pending) return;
    const { session_id, variant, include_notes, start, end, context } = form;
    const request = { session_id, action };
    if (action !== 'original') {
      Object.assign(request, { expected_rows: form.rows, variant, include_notes, context_seconds: Number(context) });
      if (start.trim()) request.start = start.trim();
      if (end.trim()) request.end = end.trim();
    }
    form.message = form.error = form.report = null;
    form.pending = true;
    this.update();
    try {
      const response = await this.fetchWithAuth('/api/victron_charge_control/export', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(request),
      });
      if (this.form !== form) return;
      if (!response.ok) {
        form.error = EXPORT_ERRORS.get(response.status) ?? 'Export failed. The recording is unchanged.';
        form.preview = null;
        form.unsupported = response.status === 409;
        return;
      }
      if (action === 'preview') {
        form.preview = await response.json();
        return;
      }
      if (include_notes) {
        form.include_notes = false;
        form.preview = null;
      }
      if (action === 'report') {
        const { report } = await response.json();
        if (this.form !== form) return;
        try {
          await window.navigator.clipboard.writeText(report);
          form.message = 'Report copied.';
        } catch {
          form.report = report;
          form.error = 'Clipboard unavailable. Select and copy the report below.';
        }
      } else {
        const blob = await response.blob();
        if (this.form === form) saveArchive(blob, action === 'original' ? 'personal-original' : variant);
      }
    } catch {
      form.error = 'Export failed. The recording is unchanged.';
    } finally {
      form.pending = false;
      this.update();
    }
  }

  close(session_id) {
    if (this.form?.session_id === session_id) this.form = null;
  }

  render(session, counts, timestamp, range) {
    const open = session.session_id === this.form?.session_id;
    const form = this.form;
    const preview = form?.preview;
    const button = (label, action) => html`<button ?disabled=${form.pending}
      @click=${() => this.submit(action)}>${label}</button>`;
    const time = (label, name) => html`<label>${label}
      <input type="text" placeholder="YYYY-MM-DDThh:mm:ssZ" .value=${live(form[name])} ?disabled=${form.pending}
        @input=${event => this.edit(name, event.target.value)}>
    </label>`;
    return html`
      <button aria-expanded=${open} @click=${() => {
        this.form = open ? null : {
          session_id: session.session_id, rows: session.total_rows, variant: 'support', include_notes: false,
          start: range?.start ?? '', end: range?.end ?? '', context: '0',
        };
        this.update();
      }}>${open ? 'Close export' : range ? 'Export this range' : 'Export recording'}</button>
      ${open ? html`
        <p>Consumption patterns, exact times and prices can reveal household activity. Review any free text before sharing.</p>
        ${form.unsupported ? button('Download Personal original', 'original') : html`
          <label>Export variant
            <select .value=${live(form.variant)} ?disabled=${form.pending}
              @change=${event => this.edit('variant', event.target.value)}>
              <option value="support">Support</option>
              <option value="personal">Personal</option>
            </select>
          </label>
          ${html`<label>Include note text once
            <input type="checkbox" .checked=${live(form.include_notes)} ?disabled=${form.pending}
              @change=${event => this.edit('include_notes', event.target.checked)}>
          </label>`}
          <p>Leave both times blank for the whole recording. Use ISO dates with Z or a UTC offset such as +02:00.</p>
          ${time('Start time', 'start')}
          ${time('End time', 'end')}
          <label>Preceding seconds
            <input type="number" min="0" max="86400" .value=${live(form.context)} ?disabled=${form.pending}
              @input=${event => this.edit('context', event.target.value)}>
          </label>
          ${button('Preview export', 'preview')}
          ${preview ? html`
            <p>Included from ${timestamp(preview.start)} to ${timestamp(preview.end)}</p>
            <div class="record-stats">${counts(preview.coverage)}</div>
            ${preview.context_truncated ? html`<p>Preceding history is shorter than requested.</p>` : nothing}
            ${preview.missing_context.length ? html`<p>Missing context · ${preview.missing_context.join(', ')}</p>` : nothing}
            <div class="record-presets">${button('Download ZIP', 'download')}${button('Copy report', 'report')}</div>
          ` : nothing}
        `}
        ${form.pending ? html`<p role="status">Preparing export…</p>` : nothing}
        ${form.message ? html`<p role="status">${form.message}</p>` : nothing}
        ${form.error ? html`<p role="alert">${form.error}</p>` : nothing}
        ${form.report ? html`<textarea readonly aria-label="Incident report" .value=${form.report}></textarea>` : nothing}
      ` : nothing}
    `;
  }
}
