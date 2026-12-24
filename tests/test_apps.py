"""Console's own apps (Android, and the desktop's window), as the house sees them: registered like any phone app, so what
Console tells the phones reaches them, and ending one ends its own sign-in and nobody else's. Also what the desktop's
window does by itself (www/console-desktop.js), run with Node."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from homeassistant.setup import async_setup_component

from tests.test_devices import _end, _of, _phone, _switches, site  # noqa: F401 (site is a fixture)
from tests.test_people import RAM, _allowed

APP = "https://site.example/auth/client/x"  # what the site calls an app of ours
DESKTOP = Path(__file__).parents[1] / "custom_components/console/www/console-desktop.js"


@pytest.fixture
async def notify(hass):
    """Home Assistant's notify actions, there before the phone apps as on a real house."""
    assert await async_setup_component(hass, "notify", {})


async def _ours(hass, client, user, name, how):
    """One of Console's apps, signed in and registered as it does it."""
    sign_in = await hass.auth.async_create_refresh_token(user, APP, credential=user.credentials[0])
    token = hass.auth.async_create_access_token(sign_in)
    answer = await client.post("/api/mobile_app/registrations", headers={"Authorization": f"Bearer {token}"}, json={
        "app_id": "com.quantumquadtrees.console", "app_name": "Console", "app_version": "1", "device_name": name, "device_id": name,
        "manufacturer": "x", "model": "x", "os_name": "Android", "os_version": "1", "supports_encryption": False, "app_data": {**how, "console_sign_in": sign_in.id}})
    assert answer.status == 201, await answer.text()
    await hass.async_block_till_done()
    return sign_in, token, (await answer.json())["webhook_id"]


async def test_a_nudge_reaches_the_phone_app_through_the_site(hass, notify, site, console, aioclient_mock):  # noqa: F811
    aioclient_mock.post("https://site.example/_console/push", status=201, json={"message": "Sent."})
    ram = (await _allowed(hass, site, RAM)).user
    _, _, webhook = await _ours(hass, site, ram, "Console on Pixel", {"push_url": "https://site.example/_console/push", "push_token": "fid"})
    assert await console.nudges.push("t", "Hall sensor", "It stopped.", actions=[{"action": "CONSOLE_FIX__1", "title": "Try to fix"}], now=True) == "sent"
    await hass.async_block_till_done()
    (_, _, sent, _), = aioclient_mock.mock_calls
    assert (sent["push_token"], sent["registration_info"]["webhook_id"], sent["title"], sent["message"]) == ("fid", webhook, "Hall sensor", "It stopped.")
    assert sent["data"]["tag"] == "t" and sent["data"]["actions"][0]["title"] == "Try to fix"


async def test_a_nudge_reaches_the_desktop_while_it_runs(hass, notify, site, console, hass_ws_client):  # noqa: F811
    ram = (await _allowed(hass, site, RAM)).user
    _, token, webhook = await _ours(hass, site, ram, "Console on Mac", {"push_websocket_channel": True})
    ws = await hass_ws_client(hass, token)
    await ws.send_json_auto_id({"type": "mobile_app/push_notification_channel", "webhook_id": webhook, "support_confirm": False})
    assert (await ws.receive_json())["success"]
    await console.nudges.push("t", "Hall sensor", "It stopped.", now=True)
    note = (await ws.receive_json())["event"]
    assert (note["title"], note["message"], note["data"]["tag"], note["data"]["url"]) == ("Hall sensor", "It stopped.", "t", "/console-home")


async def test_ending_one_of_ours_ends_its_own_sign_in_and_no_other(hass, site):  # noqa: F811
    ram = (await _allowed(hass, site, RAM)).user
    phone, _, webhook = await _ours(hass, site, ram, "Console on Pixel", {"push_url": "https://site.example/p", "push_token": "fid"})
    desktop, _, _ = await _ours(hass, site, ram, "Console on Mac", {"push_websocket_channel": True})
    iphone, _ = await _phone(hass, site, ram, "iPhone", "ios")
    rows = {one["name"]: one for one in (await _of(site, ram))["devices"]}
    assert {name for name, one in rows.items() if one["kind"] == "phone"} == {"Console on Pixel", "Console on Mac", "iPhone"}
    assert all(rows[name]["also"] == [] for name in ("Console on Pixel", "Console on Mac", "iPhone"))
    assert "site.example" not in rows  # the app's sign-in is its phone's row, not another device
    assert rows["Console on Pixel"]["seen"]
    assert await _end(site, user=ram.id, device=rows["Console on Pixel"]["id"]) == 200
    await hass.async_block_till_done()
    assert hass.auth.async_get_refresh_token(phone.id) is None and not await _switches(site, webhook)
    assert hass.auth.async_get_refresh_token(desktop.id) and hass.auth.async_get_refresh_token(iphone.id)
    assert await _end(site, user=ram.id, device=rows["iPhone"]["id"]) == 200
    assert hass.auth.async_get_refresh_token(iphone.id) is None and hass.auth.async_get_refresh_token(desktop.id)


RUN = """
const kept = new Map(), log = [], posts = [];
globalThis.localStorage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v) };
globalThis.location = { href: "https://site.example/console-home", origin: "https://site.example" };
globalThis.history = { pushState: (a, b, to) => log.push(["page", to]) };
globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
globalThis.window = { focus: () => log.push(["focus"]), open: (to) => log.push(["open", to]), dispatchEvent: () => {} };
Object.defineProperty(globalThis, "navigator", { value: { userAgent: process.argv[2] }, configurable: true });
const notes = [];
globalThis.Notification = class { constructor(title, o) { Object.assign(this, { title, ...o }); notes.push(this); } close() { log.push(["closed", this.tag]); } static async requestPermission() { return "granted"; } };
const token = (iss) => `h.${Buffer.from(JSON.stringify({ iss })).toString("base64url")}.s`;
globalThis.fetch = async (path, o) => { posts.push(JSON.parse(o.body)); return { ok: true, json: async () => ({ webhook_id: `w${posts.length}` }) }; };
let gone = null, ready = null; const heard = [];
const conn = {
  addEventListener: (what, then) => { ready = then; },
  sendMessagePromise: async () => ({ notify: { mobile_app_console_on_mac: {} } }),
  subscribeMessage: async (then, m) => { if (m.webhook_id === gone) throw { code: "not_found" }; heard.push(m.webhook_id); conn.say = then; },
};
const { Desktop } = await import(process.argv[1]);
const auth = { accessToken: token("one"), expired: false };
const app = new Desktop({ auth, conn });
await app.start();
await ready();                                 // the connection came back: the same registration
gone = "w1"; await app.listen();               // an admin ended it, and this sign-in still holds
auth.accessToken = token("two"); await app.listen(); // signed in again
conn.say({ title: "Hall sensor", message: "It stopped.", data: { tag: "t", url: "/console-home?x=1" } });
notes[0].onclick();
conn.say({ message: "clear_notification", data: { tag: "t" } });
conn.say({ message: "Out", data: { url: "https://elsewhere.example/a" } }); notes[1].onclick();
conn.say({ message: "No", data: { url: "javascript:alert(1)" } }); notes[2].onclick();
console.log(JSON.stringify({ heard, posts, log, notes: notes.map((n) => [n.title, n.body]) }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_desktops_window_registers_once_and_shows_what_comes():
    agent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Console/1.0 Chrome/140 Electron/38.1.0 Safari/537.36"
    done = subprocess.run(["node", "--input-type=module", "-e", RUN, DESKTOP.as_uri(), agent], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said["heard"] == ["w1", "w1", "w2", "w3"]
    assert [one["device_name"] for one in said["posts"]] == ["Console on Mac 2"] * 3, "a name of its own, and it keeps it"
    assert all(one["os_version"] for one in said["posts"]), "Home Assistant can't load an app without it"
    assert len({one["device_id"] for one in said["posts"]}) == 1
    assert [one["app_data"]["console_sign_in"] for one in said["posts"]] == ["one", "one", "two"]
    assert said["notes"] == [["Hall sensor", "It stopped."], ["Console", "Out"], ["Console", "No"]]
    assert said["log"] == [["closed", "t"], ["focus"], ["page", "/console-home?x=1"], ["closed", "t"],
                           ["closed", None], ["focus"], ["open", "https://elsewhere.example/a"], ["closed", None], ["focus"]]


def test_a_browser_is_left_alone():
    script = DESKTOP.read_text()
    assert 'if (/\\bElectron\\//.test(navigator.userAgent)' in script
