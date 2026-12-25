// Ignore late replies from previous requests, connections and hidden views.
export class WebSocketPoller {
  constructor(read, onState, period, { offline = null, expirePending = false } = {}) {
    this.read = read;
    this.period = period;
    this.offline = offline;
    this.expirePending = expirePending;
    this.onState = onState;
    this.generation = 0;
    this.onReady = () => this.start();
    this.onDisconnected = () => this.pause();
  }

  setActive(active, connection) {
    if (this.active === active && this.connection === connection) return;
    this.stop();
    this.active = active;
    this.connection = connection;
    if (!active) return;
    connection?.addEventListener?.('ready', this.onReady);
    connection?.addEventListener?.('disconnected', this.onDisconnected);
    if (connection?.connected !== false) this.start();
    else this.pause();
  }

  start() {
    if (!this.active) return;
    clearInterval(this.timer);
    this.timer = setInterval(() => {
      if (this.expirePending && this.pending) this.onState(this.offline);
      this.refresh();
    }, this.period);
    this.refresh();
  }

  cancel() {
    clearInterval(this.timer);
    this.timer = null;
    this.pending = false;
    this.generation++;
  }

  pause() {
    this.cancel();
    this.onState(this.offline);
  }

  async refresh() {
    if (!this.active || this.timer == null) return;
    this.pending = true;
    const generation = ++this.generation;
    let data;
    try {
      data = await this.read();
    } catch {
      data = this.offline;
    }
    if (this.active && generation === this.generation) {
      this.pending = false;
      this.onState(data);
    }
  }

  stop() {
    this.cancel();
    this.connection?.removeEventListener?.('ready', this.onReady);
    this.connection?.removeEventListener?.('disconnected', this.onDisconnected);
    this.active = false;
  }
}
