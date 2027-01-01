"""One sheet for what Console asks (www/console-sheet.js): the Add tab and the chat draw every kind of question with it. Run with Node."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

WWW = Path(__file__).parents[1] / "custom_components/console/www"
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")

SHEET = """
globalThis.HTMLElement = class {};
globalThis.customElements = { get() {}, define() {} };
const { need, field, brought } = await import(process.argv[1]);
const asks = JSON.parse(process.argv[2]);
console.log(JSON.stringify({ asks: asks.map((ask) => need(ask, { look_again: "Look again" })), room: brought({ rooms: [{ id: "k", name: "Kitchen" }], devices: [{ id: "d", name: "Lamp <1>", room: "k" }] }) }));
"""


@node
def test_one_sheet_draws_every_kind_of_question_for_the_add_tab_and_the_chat(tmp_path) -> None:
    for name in ("console-sheet.js", "console-hearth.js"):
        (tmp_path / name).write_text((WWW / name).read_text())
    (tmp_path / "package.json").write_text('{"type": "module"}')
    fields = [
        {"name": "user", "label": "Email", "kind": "text", "required": True}, {"name": "password", "label": "Password", "kind": "password", "required": True},
        {"name": "port", "label": "Port", "kind": "number", "required": False, "value": 80}, {"name": "tls", "label": "Use <TLS>", "kind": "boolean", "required": False, "value": True},
        {"name": "mode", "label": "Mode", "kind": "select", "required": True, "options": [{"value": "a", "label": "A"}, {"value": "b", "label": "B"}], "value": "b"},
        {"name": "rooms", "label": "Rooms", "kind": "many", "required": False, "options": [{"value": "k", "label": "Kitchen"}], "value": ["k"]},
        {"name": "names", "label": "Names", "kind": "lines", "required": False, "value": "Hall\nPorch"}, {"name": "at", "label": "At", "kind": "time", "required": False, "value": "22:00:00"},
        {"name": "day", "label": "Day", "kind": "date", "required": False}, {"name": "when", "label": "When", "kind": "datetime", "required": False, "value": "2026-12-30 08:00:00"},
        {"name": "for", "label": "For", "kind": "duration", "required": False, "value": {"minutes": 5}}, {"name": "tint", "label": "Tint", "kind": "color", "required": False, "value": "#ff8800"},
        {"name": "advanced.tries", "label": "Tries", "kind": "number", "required": True, "group": "For the curious", "in": "advanced"},
    ]
    asks = [
        {"kind": "fields", "title": "Sign in", "text": "", "fields": fields, "secret": True, "label": "Go on", "again": True},
        {"kind": "sign_in", "title": "Sign in at the maker's", "text": "", "link": "https://maker.example/in", "label": "Sign in"},
        {"kind": "choose", "title": "Which one?", "text": "", "options": [{"value": "1", "label": "The <first>"}]},
        {"kind": "do", "title": "Press the button", "text": "On the bridge.", "label": "I pressed it"},
        {"kind": "wait", "title": "Waiting", "text": "", "links": ["https://www.maker.example/app"]},
    ]
    done = subprocess.run(["node", "--input-type=module", "-e", SHEET, str(tmp_path / "console-sheet.js"), json.dumps(asks)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout)
    form, sign_in, choose, do, wait = got["asks"]
    for piece in ('<input name="f0" type="email" autocomplete="username"', '<input name="f1" type="password"', 'name="f2" type="text" inputmode="decimal"', 'value="80"',
                  '<input type="checkbox" name="f3" checked>', "Use &lt;TLS&gt;", '<option value="b" selected>B</option>', '<fieldset class="f"><legend>Rooms <span class="soft">(optional)</span></legend><div class="boxes"><label><input type="checkbox" name="f5" value="k" checked>Kitchen</label>',
                  '<textarea name="f6"', "Hall\nPorch</textarea>", '<input name="f7" type="time" value="22:00">', '<input name="f8" type="date" value="">',
                  '<input name="f9" type="datetime-local" value="2026-12-30T08:00">', 'name="f10.minutes" type="text" inputmode="numeric" aria-label="For: minutes" value="5"',
                  '<input name="f11" type="color" value="#ff8800">', '<p class="group">For the curious</p><label class="f">Tries<input name="f12"',
                  "The AI never sees it.", '<button class="go" type="submit">Go on</button>', 'data-act="relook">Look again</button>'):
        assert piece in form, piece
    assert 'href="https://maker.example/in"' in sign_in and 'data-act="choose" data-value="1">The &lt;first&gt;</button>' in choose
    assert 'data-act="did">I pressed it</button>' in do and ">Open maker.example</a>" in wait and "I'll carry on as soon as it's done." in wait
    assert got["room"] == '<div class="new"><div><span>Lamp &lt;1&gt;</span><select data-device="d" aria-label="Room for Lamp &lt;1&gt;"><option value="">Which room?</option><option value="k" selected>Kitchen</option></select></div></div>'
    # The Add tab draws with it, and keeps no renderer of its own.
    add = (WWW / "console-add.js").read_text()
    assert 'from "./console-sheet.js"' in add and "_field(" not in add and "_need(" not in add


@node
def test_a_sign_in_link_is_only_ever_a_web_address_or_a_page_of_this_house(tmp_path) -> None:
    """The address comes from an integration's own setup, or from Music Assistant: one that would run as a script
    in Console's page when tapped is never made a link."""
    for name in ("console-sheet.js", "console-hearth.js"):
        (tmp_path / name).write_text((WWW / name).read_text())
    (tmp_path / "package.json").write_text('{"type": "module"}')
    links = ["https://maker.example/in", "/console-music", "javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,<script>1</script>", "//elsewhere.example/in", None]
    asks = [{"kind": "sign_in", "title": "Sign in", "text": "", "link": link, "label": "Sign in"} for link in links]
    done = subprocess.run(["node", "--input-type=module", "-e", SHEET, str(tmp_path / "console-sheet.js"), json.dumps(asks)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    web, here, *bad = json.loads(done.stdout)["asks"]
    assert 'href="https://maker.example/in"' in web and 'href="/console-music"' in here
    assert all('href="#"' in one and "alert" not in one and "elsewhere" not in one and "script" not in one.lower() for one in bad)
