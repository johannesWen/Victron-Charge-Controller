import { html, svg, nothing } from 'lit';
import { createRef, ref } from 'lit/directives/ref.js';

const PLOTS = [
  ['Power', 'W', { grid_power: 'Grid', battery_power: 'Battery', solar_surplus: 'Solar surplus' }],
  ['SOC', '%', { soc: 'SOC', min_soc: 'Min', max_soc: 'Max', minimum_soc: 'ESS minimum', active_limit: 'Active limit' }],
  ['Setpoint', 'W', { target_setpoint: 'Calculated', sent: 'Sent', observed: 'Observed' }],
  ['Prices', 'EUR/kWh', { buy_price: 'Buy', sell_price: 'Sell' }],
];
const STATES = {
  mode: 'Mode', desired_action: 'Desired Action', dispatch: 'Dispatch',
  scheduled: 'Scheduled demand', plan: 'Fixed plan',
};
const COLORS = ['#2584d5', '#d97510', '#139978', '#b9529e', '#9170db'];

// Keep ordering and inclusive boundaries even for multiple events in one millisecond.
function micros(iso) {
  return Date.parse(iso) * 1000 + Number((iso.match(/\.(\d+)/)?.[1] ?? '').padEnd(6, '0').slice(3, 6));
}

function atPosition({ start, end }, position) {
  if (position <= 0) return start;
  if (position >= 1) return end;
  const time = micros(start) + Math.round((micros(end) - micros(start)) * position);
  const iso = new Date(Math.floor(time / 1000)).toISOString();
  return iso.slice(0, -1) + String(time % 1000).padStart(3, '0') + 'Z';
}

function legend(name, color) {
  return html`<span><i style=${'background:' + color}></i>${name}</span>`;
}

const MARKER_TYPES = {
  fault: ['Fault', '#d7373f'], change: ['Change', '#2584d5'], note: ['Private note', '#9170db'],
  marker: ['Event marker', '#139978'], gap: ['Gap', '#92979f'],
};

function plots({ start, end, series, markers }, select) {
  const origin = micros(start);
  const span = Math.max(1, micros(end) - origin);
  const x = time => 1000 * (micros(time) - origin) / span;
  return html`
    ${PLOTS.map(([title, unit, keys]) => {
      const traces = Object.entries(keys).map(([key, name], i) => ({
        name, points: series[key] ?? [], color: COLORS[i],
      }));
      const values = traces.flatMap(trace => trace.points.map(([, v]) => v)).filter(Number.isFinite);
      const high = Math.max(...values);
      const low = Math.min(...values);
      const y = value => high === low ? 32 : 60 - 56 * (value - low) / (high - low);
      return html`
        <div class="plot-key">
          <strong>${title}</strong>
          ${values.length ? `${low}${low === high ? '' : ' – ' + high} ${unit}` : 'Unavailable'}
          ${traces.map(({ name, color, points }) =>
            points.some(([, value]) => value != null) ? legend(name, color) : html`<span>${name} —</span>`)}
        </div>
        ${values.length ? svg`
          <svg class="plot" viewBox="0 0 1000 64" preserveAspectRatio="none" role="img" aria-label=${title}>
            ${high > 0 && low < 0 ? svg`<path stroke="var(--vcc-border)" d=${`M0 ${y(0)}H1000`} />` : nothing}
            ${traces.map(({ name, points, color }) => {
              let d = '', move = true;
              for (const [time, value] of points) {
                if (value == null) { move = true; continue; }
                // A short round-capped stroke keeps isolated observations visible.
                const point = `${x(time)} ${y(value)}`;
                d += move ? `M${point}h.01` : `L${point}`;
                move = false;
              }
              return svg`<path aria-label=${name} fill="none" stroke=${color} stroke-width="2"
                stroke-linecap="round" vector-effect="non-scaling-stroke" d=${d} />`;
            })}
          </svg>` : nothing}
      `;
    })}
    ${Object.entries(STATES).map(([key, label]) => {
      const points = series[key] ?? [];
      const names = [...new Set(points.map(([, v]) => v).filter(v => v != null))];
      return html`
        <div class="plot-key"><strong>${label}</strong>
          ${names.length ? names.map((value, i) => legend(value, COLORS[i % COLORS.length])) : 'Unavailable'}
        </div>
        ${names.length ? svg`
          <svg class="plot bands" viewBox="0 0 1000 10" preserveAspectRatio="none" role="img" aria-label=${label}>
            ${points.map(([time, value], i) => value == null ? nothing : svg`
              <rect x=${x(time)} width=${Math.max(1, x(points[i + 1]?.[0] ?? end) - x(time))} height="10"
                fill=${COLORS[names.indexOf(value) % COLORS.length]} />`)}
          </svg>` : nothing}
      `;
    })}
    ${markers.length ? html`
      <div class="plot-key">
        ${Object.values(MARKER_TYPES).map(([name, color]) => legend(name, color))}
      </div>
      <svg class="plot markers" viewBox="0 0 1000 50" preserveAspectRatio="none" aria-hidden="true">
        ${markers.map(item => svg`
          <rect x=${Math.max(0, Math.min(990, x(item.timestamp) - 5))} y=${Object.keys(MARKER_TYPES).indexOf(item.kind) * 10}
            fill=${MARKER_TYPES[item.kind][1]} width="10" height="10"
            @click=${event => { event.stopPropagation(); return select(item); }} />`)}
      </svg>
      ${markers.filter(item => item.gap_start && item.gap_end).map(item => html`
        <div class="plot-gap" style=${`left:${x(item.gap_start) / 10}%;width:${(x(item.gap_end) - x(item.gap_start)) / 10}%`}></div>`)}
    ` : nothing}
    <div class="plot-axis"><span>${start.slice(11, 19)}</span> UTC <span>${end.slice(11, 19)}</span></div>
  `;
}

const SEVERITY = { critical: 'Critical', warning: 'Warning', observation: 'Observation' };

export class RecordingChart {
  constructor(session_id, callWS, update, exports, notes) {
    this.session_id = session_id;
    this.cursor = createRef();
    this.callWS = callWS;
    this.update = update;
    this.notes = notes;
    this.exports = exports;
  }

  async load(range = {}) {
    this.exports.close(this.session_id);
    const request = this.request = {
      type: 'victron_charge_control/recording_chart', session_id: this.session_id, ...range,
    };
    this.selection = this.plots = this.error = null;
    this.update();
    try {
      const data = await this.callWS(request);
      if (this.request !== request) return;
      this.data = data;
      this.plots = plots(data, item => this.select(item));
    } catch {
      if (this.request !== request) return;
      this.error = true;
    }
    this.update();
  }

  async select(item) {
    const { sequence, timestamp } = item;
    const { start, end } = this.data;
    const selection = this.selection = { timestamp, item };
    this.update();
    try {
      selection.point = await this.callWS({
        type: 'victron_charge_control/recording_point', session_id: this.session_id, start, end,
        ...(sequence == null ? { at: timestamp } : { sequence }),
      });
      const { row } = selection.point;
      if (sequence != null) selection.timestamp = row?.timestamp ?? timestamp;
      if (this.selection === selection && row?.has_note) {
        const notes = await this.notes(row.sequence);
        selection.note = notes?.[row.sequence];
      }
    } catch {
      selection.error = true;
    }
    this.update();
  }

  findings(timestamp) {
    const { findings, severity } = this.data;
    return html`
      <div class="section-header">Retrospective findings</div>
      <div class="plot-key">
        ${Object.entries(SEVERITY).map(([key, name]) => html`<strong data-severity=${key}>${name} ${severity[key] ?? 0}</strong>`)}
      </div>
      ${findings.length ? html`
        <p>These are leads for investigation. Select one to inspect the recorded evidence.</p>
        <div class="plot-findings">
          ${findings.map(item => html`
            <button aria-current=${this.selection?.item === item} @click=${() => {
              this.cursor.value?.focus();
              return this.select(item);
            }}>
              <strong data-severity=${item.severity}>${SEVERITY[item.severity]}</strong> · ${item.rule} v${item.version}
              <div>${timestamp(item.timestamp)} · #${item.sequence}</div>
              <div>Threshold · ${item.threshold}</div>
              <div>${item.evidence}</div>
            </button>
          `)}
        </div>
        ${findings.length < Object.values(severity).reduce((a, b) => a + b, 0)
          ? html`<p>Showing ${findings.length} findings. Narrow the range to see more.</p>` : nothing}
      ` : nothing}
    `;
  }

  markers(timestamp) {
    const { markers } = this.data;
    if (!markers.length) return nothing;
    return html`
      ${markers.some(m => m.group_end) ? html`
        <p>Some gaps are grouped. Only the first gap in each group is shaded. Select a group to zoom in.</p>
      ` : nothing}
      <label>Jump to marker
        <select @change=${event => {
          const item = markers.find(m => m.sequence === Number(event.target.value));
          event.target.value = '';
          if (item) return this.select(item);
        }}>
          <option value="" disabled selected>Choose an event</option>
          ${markers.map(item => html`
            <option value=${item.sequence}>${MARKER_TYPES[item.kind][0]} ${item.count > 1 ? '×' + item.count : ''}
              · ${timestamp(item.timestamp)} · #${item.sequence}</option>`)}
        </select>
      </label>
    `;
  }

  evidence(pointEvidence, at) {
    const selection = this.selection;
    if (!selection || selection.dragging) return nothing;
    if (selection.error) return html`<p role="alert">Could not load this point.</p>`;
    if (!selection.point) return html`<p role="status">Loading evidence…</p>`;
    const { previous, next } = selection.point;
    const group = selection.item.group_end ? selection.item : this.data.markers.find(m =>
      m.group_end && micros(m.gap_start) <= micros(at) && micros(at) <= micros(m.group_end));
    const step = (name, sequence) => html`
      <button ?disabled=${sequence == null} @click=${() => this.select({ sequence, timestamp: at })}>${name}</button>`;
    return html`
      <div class="record-presets">${step('Previous row', previous)}${step('Next row', next)}</div>
      ${this.data.markers.some(m => m.gap_start && micros(m.gap_start) <= micros(at) && micros(at) < micros(m.gap_end))
        ? html`<p>Cursor inside a gap. Earlier evidence may be outdated.</p>` : nothing}
      ${group ? html`
        <button @click=${() => this.load({ start: group.gap_start, end: group.group_end })}>Zoom to grouped gaps</button>
      ` : nothing}
      ${pointEvidence(selection.point, selection.note)}
    `;
  }

  render(session, counts, timestamp, pointEvidence) {
    if (this.error) return html`<p role="alert">Could not load charts.</p>`;
    if (!this.plots) return html`<p role="status">Loading charts…</p>`;
    const { start, end } = this.data;
    const at = this.selection?.timestamp ?? start;
    const position = (micros(at) - micros(start)) / Math.max(1, micros(end) - micros(start));
    const setBound = (label, range) => html`
      <button ?disabled=${position <= 0 || position >= 1} @click=${() => this.load(range)}>${label}</button>`;
    return html`
      ${this.findings(timestamp)}
      <div class="section-header">Timeline · UTC
        ${this.data.time_zone ? html`<span>Recorded in ${this.data.time_zone}</span>` : nothing}
      </div>
      <div>${timestamp(start)} – ${timestamp(end)}</div>
      <p>Tap a chart or move the cursor to inspect the last recorded row at that time.</p>
      <div class="plot-area" @click=${event => {
        const { left, width } = event.currentTarget.getBoundingClientRect();
        return this.select({ timestamp: atPosition(this.data, (event.clientX - left) / width) });
      }}>
        ${this.plots}
        <div class="plot-cursor" style=${'left:' + position * 100 + '%'}></div>
      </div>
      <input ${ref(this.cursor)} class="plot-slider" aria-label="Chart cursor" aria-valuetext=${timestamp(at)}
        type="range" min="0" max="1000" .value=${String(Math.round(position * 1000))}
        @input=${event => {
          this.selection = { timestamp: atPosition(this.data, event.target.value / 1000), dragging: true };
          this.update();
        }}
        @change=${event => this.select({ timestamp: atPosition(this.data, event.target.value / 1000) })}>
      <div>Cursor · ${timestamp(at)}</div>
      <div class="record-presets">
        ${setBound('Set start', { start: at, end })}
        ${setBound('Set end', { start, end: at })}
        ${html`<button @click=${() => this.load()}>Whole recording</button>`}
      </div>
      ${this.markers(timestamp)}
      ${this.exports.render(session, counts, timestamp, this.data)}
      ${this.evidence(pointEvidence, at)}
    `;
  }
}
