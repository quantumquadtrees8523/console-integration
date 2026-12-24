// Notifications in Console's desktop app (Electron), whose window is these pages. It's registered with the house as
// a phone app is, so whatever notifies the phones notifies this computer too. They come over Home Assistant's own
// connection, so they arrive while the app is running, its window hidden or not. In a browser this does nothing:
// nobody asked it to (console-relay, protocol/tunnel.md, "Notifications for Console's own apps").
const KEPT = "consoleDesktop"; // { device, name, webhook, signIn }
const CLEAR = "clear_notification"; // Home Assistant's word for taking one back
const AGAIN_S = [2, 10, 60];

const read = () => { try { return JSON.parse(localStorage.getItem(KEPT)) || {}; } catch (e) { return {}; } };
const wait = (s) => new Promise((done) => setTimeout(done, s * 1000));

// Which of the person's sign-ins this is: Home Assistant's own id for it, which is no secret.
const signInOf = (token) => JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).iss;

const computer = (agent) => (/Mac/.test(agent) ? "Mac" : /Windows/.test(agent) ? "PC" : "computer");

export class Desktop {
  constructor({ auth, conn }, agent = navigator.userAgent) {
    this.auth = auth; this.conn = conn; this.agent = agent; this.shown = new Map();
  }

  async start() {
    if (await Notification.requestPermission() !== "granted") return;
    this.conn.addEventListener("ready", () => this.listen()); // after every reconnect
    await this.listen();
  }

  async listen() {
    const turn = (this.turn = (this.turn || 0) + 1);
    for (let n = 0; turn === this.turn; n += 1) {
      try { return await this._listen(); } catch (e) {
        if (n >= AGAIN_S.length) return console.warn("Console: no notifications here for now", e);
        await wait(AGAIN_S[n]); // a house that is still starting
      }
    }
  }

  async _listen() {
    const kept = read();
    const known = kept.webhook && kept.signIn === signInOf(this.auth.accessToken);
    if (!known) return this._hear(await this._register(kept));
    try { return await this._hear(kept.webhook); } catch (e) {
      if (!e || !["not_found", "unauthorized"].includes(e.code)) throw e;
      return this._hear(await this._register(kept)); // the house has let it go
    }
  }

  _hear(webhook) {
    return this.conn.subscribeMessage((note) => this.show(note),
      { type: "mobile_app/push_notification_channel", webhook_id: webhook, support_confirm: false }, { resubscribe: false });
  }

  async _register(kept) {
    if (this.auth.expired) await this.auth.refreshAccessToken();
    const device = kept.device || Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
    const name = kept.name || await this._free(`Console on ${computer(this.agent)}`);
    const signIn = signInOf(this.auth.accessToken);
    const electron = (/Electron\/(\S+)/.exec(this.agent) || [])[1] || "1";
    const answer = await fetch("/api/mobile_app/registrations", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${this.auth.accessToken}` },
      body: JSON.stringify({
        app_id: "com.quantumquadtrees.console.desktop", app_name: "Console", app_version: electron,
        device_id: device, device_name: name, manufacturer: "Console", model: computer(this.agent), os_name: computer(this.agent),
        os_version: electron, // Home Assistant calls it optional, and can't load the app without it
        supports_encryption: false, app_data: { push_websocket_channel: true, console_sign_in: signIn },
      }),
    });
    if (!answer.ok) throw new Error(`registration ${answer.status}`);
    const webhook = (await answer.json()).webhook_id;
    localStorage.setItem(KEPT, JSON.stringify({ device, name, webhook, signIn }));
    return webhook;
  }

  // Home Assistant tells these apart by name alone: of two "Console on Mac"s, one would never hear a thing.
  async _free(name) {
    const taken = (await this.conn.sendMessagePromise({ type: "get_services" })).notify || {};
    for (let n = 1; ; n += 1) {
      const one = n === 1 ? name : `${name} ${n}`;
      if (!taken[`mobile_app_${one.toLowerCase().replace(/ /g, "_")}`]) return one;
    }
  }

  show(note) {
    const data = note.data || {}, tag = data.tag;
    if (note.message === CLEAR) { const old = this.shown.get(tag); if (old) old.close(); this.shown.delete(tag); return; }
    const made = new Notification(note.title || "Console", { body: note.message, ...(tag ? { tag, renotify: true } : {}) });
    if (tag) this.shown.set(tag, made);
    made.onclick = () => { made.close(); window.focus(); this.go(data.url || data.clickAction); };
  }

  go(to) {
    if (typeof to !== "string" || !to) return;
    const at = new URL(to, location.href);
    if (!/^https?:$/.test(at.protocol)) return;
    if (at.origin !== location.origin) { window.open(at.href, "_blank", "noopener"); return; }
    history.pushState(null, "", at.pathname + at.search + at.hash);
    window.dispatchEvent(new CustomEvent("location-changed"));
  }
}

if (/\bElectron\//.test(navigator.userAgent) && window.hassConnection && window.Notification) {
  window.hassConnection.then((house) => new Desktop(house).start()).catch((e) => console.warn("Console: no notifications here", e));
}
