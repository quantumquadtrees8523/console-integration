"""Console's own look (owner, 2026-12-30): its name first and Home Assistant credited under it, smaller; Home
Assistant's sidebar and name out of the way on every page; and no card of Console's that sends anyone to Home
Assistant's settings, but the one plainly labelled way for someone who manages the house."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from homeassistant.components import frontend

from custom_components.console import wording

WWW = Path(__file__).parents[1] / "custom_components/console/www"
CREDIT = "Built on Home Assistant, a project of the Open Home Foundation"
node = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")


async def _status(client) -> dict:
    await client.send_json_auto_id({"type": "console/status"})
    return (await client.receive_json())["result"]


async def test_the_credit_is_in_console_settings_under_consoles_name_and_smaller(hass, console, hass_ws_client) -> None:
    assert wording.CREDIT == CREDIT
    about = (await _status(await hass_ws_client(hass)))["about"]
    assert about["credit"] == CREDIT
    page = (WWW / "console-panel.js").read_text()
    # General ends with it: Console's own name, then the credit, each drawn from what the box said.
    drawn = page[page.index("  _about(s) {"):]
    assert drawn.index('<p class="mark">Console</p>') < drawn.index('<p class="credit">${esc(about.credit)}</p>')
    assert "${this._about(s)}" in page[page.index("  _settings(s) {"):page.index("  _about(s) {")]
    size = {name: float(re.search(rf"\.about \.{name} \{{[^}}]*font-size: ([\d.]+)px", page).group(1)) for name in ("mark", "credit")}
    assert size["credit"] * 2 <= size["mark"]  # a credit, not a second name


async def test_only_advanced_leads_to_home_assistants_settings_and_only_for_who_manages_the_house(hass, console, hass_ws_client, hass_read_only_access_token) -> None:
    leads = [(path.name, line.strip()) for path in sorted(WWW.glob("*.js")) for line in path.read_text().splitlines() if re.search(r"""["'`(=]/config\b""", line)]
    assert len(leads) == 1, leads
    name, line = leads[0]
    assert name == "console-panel.js" and line == '<div class="row"><a href="/config">${esc(more.open)}</a></div><p class="soft">${esc(more.back)}</p></section>` : ""}'
    # No card names another page of Home Assistant's own either (its tools, its dashboards, its history). One stays, for
    # everyone: each person's own Home Assistant sign-in (two-step sign-in), which only Home Assistant's own page can change.
    theirs = r"""["'`(=]/(profile|developer-tools|lovelace|hassio|logbook|history|energy|map|todo|media-browser)\b"""
    named = [(path.name, found.group(1)) for path in sorted(WWW.glob("*.js")) for found in re.finditer(theirs, path.read_text())]
    assert named == [("console-profile.js", "profile")]
    about = (await _status(await hass_ws_client(hass)))["about"]
    assert about["advanced"] == wording.ADVANCED and wording.ADVANCED["title"] == "Advanced" and "Home Assistant" in wording.ADVANCED["open"]
    assert (await _status(await hass_ws_client(hass, hass_read_only_access_token)))["about"]["advanced"] is None


async def test_every_page_loads_consoles_shell(hass, console) -> None:
    urls = hass.data[frontend.DATA_EXTRA_MODULE_URL].urls
    assert [u for u in urls if u.startswith("/console_static/") and u.endswith("/console-shell.js")]
    shell = (WWW / "console-shell.js").read_text()
    # Through what Home Assistant has for it: its own always-hide-the-sidebar event and its own sidebar setting.
    assert '"hass-dock-sidebar", { detail: { dock: "always_hidden" } }' in shell and 'type: "frontend/set_user_data", key: "sidebar"' in shell
    assert "shadowRoot" not in shell and "querySelector(\"home-assistant\")" in shell  # nothing of its pages is reached into


RUN = """
globalThis.window = { addEventListener() {}, __consoleShell: true };
const { named, sidebar } = await import(process.argv[1]);
const asked = JSON.parse(process.argv[2]);
console.log(JSON.stringify({ titles: asked.titles.map(([title, path]) => named(title, path)), sidebar: sidebar(asked.panels, asked.had) }));
"""


@node
def test_the_tab_says_console_and_the_sidebar_lists_consoles_pages(tmp_path) -> None:
    (tmp_path / "shell.js").write_text((WWW / "console-shell.js").read_text())
    (tmp_path / "package.json").write_text('{"type": "module"}')
    asked = {
        "titles": [["Home Assistant", "/"], ["Home – Home Assistant", "/console-home/home"], ["Console settings – Home Assistant", "/console"],
                   ["Settings – Home Assistant", "/config/dashboard"], ["Settings – Console", "/config"], ["", "/console-music"]],
        "panels": {name: {"url_path": name, "title": name} for name in ("lovelace", "energy", "console-home", "console", "console-music", "history")} | {"profile": {"url_path": "profile", "title": None}},
        "had": {"panelOrder": ["history", "console"], "hiddenPanels": ["energy"]},
    }
    done = subprocess.run(["node", "--input-type=module", "-e", RUN, str(tmp_path / "shell.js"), json.dumps(asked)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout)
    assert got["titles"] == ["Console", "Console", "Console", "Settings – Console", "Settings – Console", "Console"]
    assert got["sidebar"] == {"panelOrder": ["console-home", "console", "console-music", "history"], "hiddenPanels": ["energy", "lovelace", "history"]}
