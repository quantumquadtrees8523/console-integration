"""Console setting something up for a person: it answers what it can, and hands over only what needs them."""

from __future__ import annotations

import asyncio
import json
import logging

import probatio as vol
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    MockUser,
    async_mock_service,
    mock_config_flow,
    mock_integration,
    mock_platform,
)

from homeassistant import config_entries
from homeassistant.core import Context, callback
from homeassistant.data_entry_flow import AbortFlow, section
from homeassistant.helpers import area_registry as ar, device_registry as dr
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig, SerialPortSelector, TextSelector, TextSelectorConfig, TextSelectorType

from custom_components.console import connect, features, openrouter, preferences, wording
from custom_components.console.const import GLM_FLASH, MODEL_FLASH, PATH_SETUP

from .conftest import ask, link

SECRET = "correct horse battery staple"


class Pretend(config_entries.ConfigFlow):
    """A setup with one of each kind of page. `ORDER` says which ones, and the flow remembers what it was told."""

    VERSION = 1
    ORDER: tuple[str, ...] = ()
    told: dict = {}

    async def _next(self, after: str | None = None):
        left = self.ORDER[self.ORDER.index(after) + 1 :] if after else self.ORDER
        if left:
            return await getattr(self, f"async_step_{left[0]}")()
        return self.async_create_entry(title="Pretend", data={})

    async def async_step_user(self, user_input=None):
        type(self).told = {}
        return await self._next()

    async def async_step_zeroconf(self, discovery_info=None):
        self.context["title_placeholders"] = {"name": "Hallway bridge"}
        type(self).told = {"found": True}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        if user_input is not None:
            return await self._next("confirm")
        return self.async_show_form(step_id="confirm")

    async def async_step_press(self, user_input=None):
        if user_input is not None:
            type(self).told["pressed"] = True
            return await self._next("press")
        return self.async_show_form(step_id="press")

    async def async_step_region(self, user_input=None):
        if user_input is not None:
            type(self).told |= user_input
            return await self._next("region")
        return self.async_show_form(step_id="region", description_placeholders={"owner": "sam@example.com"}, data_schema=vol.Schema({
            vol.Required("region"): SelectSelector(SelectSelectorConfig(options=["europe", "north_america"])),
            vol.Required("country"): str, vol.Optional("port", default=80): int}))

    async def async_step_login(self, user_input=None):
        errors = {}
        if user_input is not None:
            type(self).told |= user_input
            if user_input["password"] == SECRET:
                return await self._next("login")
            errors["base"] = "invalid_auth"
        return self.async_show_form(step_id="login", errors=errors, data_schema=vol.Schema({
            vol.Required("username"): str, vol.Required("password"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)), vol.Optional("port", default=443): int}))

    async def async_step_away(self, user_input=None):
        if user_input is not None:
            return self.async_external_step_done(next_step_id="back")
        return self.async_external_step(step_id="away", url="https://maker.example/authorize")

    async def async_step_back(self, user_input=None):
        type(self).told["back"] = True
        return await self._next("away")

    async def async_step_fork(self, user_input=None):
        return self.async_show_menu(step_id="fork", menu_options=["cloud", "local"])

    async def async_step_cloud(self, user_input=None):
        type(self).told["way"] = "cloud"
        return await self._next("fork")

    async def async_step_local(self, user_input=None):
        type(self).told["way"] = "local"
        return await self._next("fork")

    async def async_step_refuse(self, user_input=None):
        raise AbortFlow("cannot_connect")


WORDS = {
    "component.hue.config.step.confirm.description": "Do you want to set up {name}?",
    "component.hue.config.step.press.description": "Press the button on the bridge, then go on.",
    "component.hue.config.step.region.title": "Where is your account?",
    "component.hue.config.step.region.description": "The account of {owner} lives in one region.",
    "component.hue.config.step.region.data.region": "Region",
    "component.hue.config.step.login.data.password": "Password",
    "component.hue.config.error.invalid_auth": "Invalid authentication",
    "component.hue.config.abort.cannot_connect": "Failed to connect",
    "component.hue.config.step.fork.menu_options.cloud": "With your account",
    "component.hue.config.step.fork.menu_options.local": "Inside the home",
}


@pytest.fixture
def pretend(hass, monkeypatch):
    """`hue`, with a setup made of the pages a test names."""

    async def setup_entry(hass, entry):
        registry = dr.async_get(hass)
        for name in ("Kitchen lamp", "Bulb 7"):
            registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("hue", name)}, name=name)
        return True

    async def unload(hass, entry):
        return True

    mock_integration(hass, MockModule("hue", async_setup_entry=setup_entry, async_unload_entry=unload))
    mock_platform(hass, "hue.config_flow", None)

    async def words(hass, language, category, integrations=None, config_flow=None):
        return {k: v for k, v in WORDS.items() if f".{category}." in k}

    monkeypatch.setattr("custom_components.console.installer.async_get_translations", words)

    @callback
    def order(*pages: str):
        flow = type("Flow", (Pretend,), {"ORDER": pages})
        return mock_config_flow("hue", flow), flow

    return order


async def run(hass, console, what="hue", **more):
    setup = await console.installer.start(what, "someone", "en", **more)
    await console.installer.settled(setup, 20)
    return setup


async def answer(hass, console, setup, values):
    await console.installer.answer(setup.id, values)
    await console.installer.settled(setup, 20)


async def test_a_setup_that_needs_nobody_is_done_by_console_alone_and_says_what_came(hass, console, model, pretend):
    kitchen = ar.async_get(hass).async_create("Kitchen")
    mocked, flow = pretend("confirm")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "done" and setup.ask is None and model.calls == []
    rows = {d["name"]: d for d in setup.result["devices"]}
    assert rows["Kitchen lamp"]["room"] == kitchen.id  # its name says where it is
    assert rows["Bulb 7"]["room"] is None and setup.result["rooms"] == [{"id": kitchen.id, "name": "Kitchen"}]
    assert console.installer.room(setup.id, rows["Bulb 7"]["id"], kitchen.id)
    assert dr.async_get(hass).async_get(rows["Bulb 7"]["id"]).area_id == kitchen.id
    # And it can be put back.
    assert await console.installer.remove(setup.id) and not hass.config_entries.async_entries("hue")


async def test_a_button_on_the_device_is_the_persons_turn_and_then_console_carries_on(hass, console, model, pretend):
    mocked, flow = pretend("press", "confirm")
    with mocked:
        setup = await run(hass, console)
        assert setup.status == "yours" and setup.ask["kind"] == "do" and setup.ask["text"].startswith("Press the button")
        assert "pressed" not in flow.told  # never claimed for them
        await answer(hass, console, setup, {})
    assert setup.status == "done" and flow.told["pressed"]


async def test_a_plain_choice_is_the_models_and_it_never_sees_a_name_on_the_page(hass, console, model, pretend):
    link(console)
    hass.config.country = "SE"
    model.say('Sure: {"values": {"region": "europe", "surprise": 1}}')
    mocked, flow = pretend("region")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "done" and flow.told == {"region": "europe", "country": "SE", "port": 80}
    asked = json.dumps(model.calls)
    assert "Where is your account?" in asked and "sam@example.com" not in asked and str(hass.config.latitude) not in asked
    assert console.paths()[PATH_SETUP]["spend_usd"] > 0  # and it's counted where it went


async def test_the_other_family_is_asked_when_the_houses_own_cannot_be_reached_and_the_person_when_neither_can(hass, console, model, pretend):
    link(console)
    hass.config.country = "SE"
    model.fail(openrouter.ModelError("http 502"))
    model.say('{"values": {"region": "europe"}}')
    mocked, flow = pretend("region")
    with mocked:
        assert (await run(hass, console)).status == "done"
    assert [c["model"] for c in model.calls] == [MODEL_FLASH, GLM_FLASH]
    preferences.change(console, "models", "glm")  # "use GLM" means here too
    model.calls.clear()
    model.fail(openrouter.ModelError("http 502"))
    model.say('{"values": {"region": "europe"}}')
    mocked, flow = pretend("region")
    with mocked:
        assert (await run(hass, console)).status == "done"
    assert [c["model"] for c in model.calls] == [GLM_FLASH, MODEL_FLASH]
    features.set_on(console, features.SETUP, False)  # no AI for this at all: the setup still works, it just asks
    model.calls.clear()
    mocked, flow = pretend("region")
    with mocked:
        setup = await run(hass, console)
        assert setup.status == "yours" and [f["name"] for f in setup.ask["fields"]] == ["region"] and model.calls == []
        await answer(hass, console, setup, {"region": "north_america"})
    assert setup.status == "done" and flow.told == {"region": "north_america", "country": "SE", "port": 80}


async def test_a_model_that_answers_with_something_not_on_the_page_is_not_believed(hass, console, model, pretend):
    link(console)
    model.say('{"values": {"region": "the moon", "country": "SE"}}')
    hass.config.country = None
    mocked, flow = pretend("region")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "yours" and "region" in [f["name"] for f in setup.ask["fields"]]


async def test_what_a_person_types_reaches_no_model_and_no_file(hass, console, model, pretend, caplog, hass_storage, hass_client):
    """A password goes from their screen into Home Assistant's own setup, and nowhere else."""
    caplog.set_level(logging.DEBUG)
    link(console)
    mocked, flow = pretend("login")
    client = await hass_client()
    with mocked:
        setup = await run(hass, console)
        assert setup.ask["kind"] == "fields" and setup.ask["secret"] is True and model.calls == []
        assert [(f["name"], f["kind"]) for f in setup.ask["fields"]] == [("username", "text"), ("password", "password")]
        reply = await client.post(f"/api/console/setup/{setup.id}", json={"username": "sam", "password": "wrong " + SECRET})
        assert reply.status == 200
        await console.installer.settled(setup, 20)
        # It didn't work: the page says so in Home Assistant's words, and the box is empty again.
        assert setup.status == "yours" and setup.ask["error"] == "Invalid authentication"
        assert all("value" not in f for f in setup.ask["fields"] if f["name"] == "password")
        await client.post(f"/api/console/setup/{setup.id}", json={"username": "sam", "password": SECRET, "extra": "x"})
        await console.installer.settled(setup, 20)
    assert setup.status == "done" and flow.told == {"username": "sam", "password": SECRET, "port": 443}
    await hass.async_block_till_done()
    everywhere = json.dumps(model.calls) + caplog.text + json.dumps(hass_storage, default=str) + json.dumps(setup.view()) + repr(setup)
    assert SECRET not in everywhere


async def test_a_sign_in_somewhere_else_is_noticed_when_it_is_done(hass, console, model, pretend):
    mocked, flow = pretend("away", "confirm")
    with mocked:
        setup = await run(hass, console)
        assert setup.ask["kind"] == "sign_in" and setup.ask["link"] == "https://maker.example/authorize"
        await hass.config_entries.flow.async_configure(setup.flow_id, {"code": "abc"})  # the maker sent them back
        await hass.async_block_till_done()
        await console.installer.settled(setup, 20)
    assert setup.status == "done" and flow.told["back"]


async def test_a_fork_is_the_models_when_it_knows_and_the_persons_when_it_does_not(hass, console, model, pretend):
    link(console)
    model.say('{"values": {"choice": "local"}}')
    mocked, flow = pretend("fork")
    with mocked:
        assert (await run(hass, console)).status == "done" and flow.told["way"] == "local"
    model.say('{"values": {}}')
    mocked, flow = pretend("fork")
    with mocked:
        setup = await run(hass, console)
        assert setup.ask["kind"] == "choose" and [o["label"] for o in setup.ask["options"]] == ["With your account", "Inside the home"]
        await answer(hass, console, setup, {"choice": "nonsense"})
        assert setup.status == "yours"
        await answer(hass, console, setup, {"choice": "cloud"})
    assert setup.status == "done" and flow.told["way"] == "cloud"


async def test_one_that_cannot_be_added_says_why_and_leaves_nothing_behind(hass, console, model, pretend):
    mocked, _ = pretend("refuse")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "stopped" and "Failed to connect" in setup.result["why"] and not hass.config_entries.async_entries("hue")
    mocked, _ = pretend("login")
    with mocked:
        setup = await run(hass, console)
        console.installer.cancel(setup.id)
    assert not hass.config_entries.flow.async_progress_by_handler("hue") and setup.id not in console.installer.setups


async def test_what_the_house_already_found_is_where_it_starts(hass, console, model, pretend):
    mocked, flow = pretend("confirm")
    with mocked:
        await hass.config_entries.flow.async_init("hue", context={"source": "zeroconf"}, data={})
        setup = await run(hass, console)
    assert setup.status == "done" and flow.told == {"found": True} and setup.log[1]["text"] == wording.SETUP_FOUND


async def test_opening_a_link_never_sets_anything_up(hass, console, model, pretend, hass_ws_client):
    """A link someone else sent could open the screen: it may show a setup that's going, never start one."""
    mocked, _ = pretend("confirm")
    client = await hass_ws_client(hass)
    with mocked:
        await client.send_json_auto_id({"type": "console/setup/follow", "what": "hue"})
        assert (await client.receive_json())["success"]
        assert (await client.receive_json())["event"] is None
    assert not hass.config_entries.async_entries("hue") and not console.installer.setups


async def test_the_screen_starts_a_setup_and_sees_every_step(hass, console, model, pretend, hass_ws_client, hass_client):
    mocked, _ = pretend("press")
    client, http = await hass_ws_client(hass), await hass_client()
    with mocked:
        setup = await (await http.post("/api/console/setup", json={"what": "hue", "language": "en"})).json()
        await client.send_json_auto_id({"type": "console/setup/follow", "setup_id": setup["id"]})
        assert (await client.receive_json())["success"]
        while (view := (await client.receive_json())["event"])["status"] == "working":
            pass
        assert view["status"] == "yours" and view["ask"]["kind"] == "do"
        await http.post(f"/api/console/setup/{setup['id']}", json={})
        while (view := (await client.receive_json())["event"])["status"] != "done":
            pass
    assert view["result"]["says"].startswith("Philips Hue is ready")
    assert (await http.post("/api/console/setup/gone", json={})).status == 404


async def test_only_an_administrator_sets_things_up(hass, console, model, pretend, hass_ws_client, hass_read_only_access_token, hass_client):
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "console/setup/follow", "what": "hue"})
    assert (await client.receive_json())["error"]["code"] == "unauthorized"
    http = await hass_client(hass_read_only_access_token)
    assert (await http.post("/api/console/setup", json={"what": "hue"})).status == 403
    assert (await http.post("/api/console/setup/anything", json={})).status == 403
    assert not console.installer.setups


async def test_one_that_only_starts_from_a_page_gets_a_button_from_the_chat(hass, console, model, pretend, monkeypatch):
    """Plex needs to know the address the house is open at, which a chat reply can't tell it (seen 2026-12-23)."""
    async def no_page(self, user_input=None):
        raise RuntimeError("No current request in context")

    monkeypatch.setattr(Pretend, "async_step_user", no_page)
    mocked, _ = pretend("confirm")
    with mocked:
        got = await connect.start(hass, "hue", "someone")
    assert got["ok"] and got["status"] == "needs_person" and got["label"] == "Set up Philips Hue" and got["link"].startswith("/console-home/add?setup=hue&at=")


async def test_asking_the_chat_runs_the_setup_and_gives_a_button_only_when_the_person_is_needed(hass, console, model, pretend):
    mocked, _ = pretend("confirm")
    with mocked:
        got = await connect.start(hass, "Philips Hue", "someone")
    assert got["status"] == "done" and got["says"].startswith("Philips Hue is ready") and "link" not in got
    mocked, _ = pretend("login")
    with mocked:
        got = await connect.start(hass, "hue", "someone")
    assert got["status"] == "needs_person" and got["link"].startswith("/console-home/add?setup=hue&at=") and got["label"] == "Go on with Philips Hue"


def _phone(hass, user, name: str) -> list:
    MockConfigEntry(domain="mobile_app", title=name, data={"device_name": name, "user_id": user.id}).add_to_hass(hass)
    return async_mock_service(hass, "notify", "mobile_app_" + name.lower().replace(" ", "_"))


async def test_the_button_is_in_the_reply_and_on_the_askers_own_phone(hass, console, model, pretend, hass_admin_user):
    link(console)
    mine, theirs = _phone(hass, hass_admin_user, "My phone"), _phone(hass, MockUser().add_to_hass(hass), "Someone else")
    model.call_tool("console__connect", {"what": "hue"})
    model.say("It needs your sign-in. I sent it to your phone too. [[setup]]")
    mocked, _ = pretend("login")
    with mocked:
        reply = await ask(hass, "could you get hue going so the hall lamp works from here", Context(user_id=hass_admin_user.id))
        await hass.async_block_till_done()
    address = mine[0].data["data"]["url"]
    assert address.startswith("/console-home/add?setup=hue&at=")
    assert reply == f"It needs your sign-in. I sent it to your phone too.\n\n[Go on with Philips Hue]({address})"
    assert len(mine) == 1 and mine[0].data["data"]["url"] == address == mine[0].data["data"]["clickAction"]
    assert theirs == []  # never sent to somebody else
    assert '"sent_to":["My phone"]' in model.calls[-1]["messages"][-1]["content"]
    assert not hass.config_entries.async_entries("hue")  # nothing is added until they've done their part


async def test_the_catalogue_shows_what_was_found_first_and_what_each_will_want(hass, console, pretend, hass_ws_client):
    MockConfigEntry(domain="sonos", title="Sonos").add_to_hass(hass)
    client = await hass_ws_client(hass)
    mocked, _ = pretend("confirm")
    with mocked:
        await hass.config_entries.flow.async_init("hue", context={"source": "zeroconf"}, data={})
        await client.send_json_auto_id({"type": "console/catalog"})
        got = (await client.receive_json())["result"]
    rows = {r["domain"]: r for r in got["all"]}
    assert got["found"][0] | {"flow_id": ""} == {"domain": "hue", "flow_id": "", "name": "Philips Hue", "device": "Hallway bridge"}
    assert rows["hue"]["how"] == "home" and rows["ring"]["how"] == "online" and rows["spotify"]["how"] == "key"
    assert rows["sonos"]["have"] is True and "have" not in rows["ring"]
    assert "input_boolean" not in rows and "demo" not in rows and "console" not in rows  # nothing that isn't a thing to connect
    assert [s["name"] for s in got["shelves"]][:2] == ["Lights", "Music and TV"] and all(d in rows for s in got["shelves"] for d in s["domains"])


async def test_whether_a_key_is_needed_is_told_without_loading_anybodys_code(hass, console, monkeypatch):
    """One service whose key check fails must never take the whole list down (seen 2026-12-23, with mcp)."""
    from homeassistant.helpers import config_entry_oauth2_flow as oauth

    from custom_components.console import catalog

    async def broken(hass, domain):
        raise LookupError(domain)

    async def cloud(hass, domain):
        return ["a way in"] if domain == "spotify" else []

    for name, provider in (("application_credentials", broken), ("other", broken), ("cloud", cloud)):
        oauth.async_add_implementation_provider(hass, name, provider)
    rows = {r["domain"]: r["how"] for r in (await catalog.listing(hass))["all"]}
    assert rows["spotify"] == "online" and rows["google_drive"] == "key" and rows["mcp"] == "key"


class More(Pretend):
    async def async_step_find(self, user_input=None):
        if user_input is not None:
            type(self).told |= user_input
            return await self._next("find")
        return self.async_show_form(step_id="find", data_schema=vol.Schema({
            vol.Required("host"): str, vol.Optional("password"): str, vol.Optional("nickname"): str,
            vol.Required("more"): section(vol.Schema({vol.Optional("verify", default=True): bool}), {"collapsed": True})}))

    async def async_step_usual(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input["url"] != "http://localhost:1":
                return await self._next("usual")
            errors["base"] = "cannot_connect"
        return self.async_show_form(step_id="usual", errors=errors, data_schema=vol.Schema({vol.Required("url", default="http://localhost:1"): str}))

    async def async_step_fork(self, user_input=None):
        return self.async_show_menu(step_id="fork", menu_options={"cloud": "Link the account (recommended)", "local": "By hand"})

    async def async_step_stick(self, user_input=None):
        if user_input is not None:
            type(self).told |= user_input
            return await self._next("stick")
        return self.async_show_form(step_id="stick", data_schema=vol.Schema({vol.Required("path"): SerialPortSelector()}))

    async def async_step_nothing(self, user_input=None):
        raise AbortFlow("no_devices_found")


@pytest.fixture
def more(pretend, monkeypatch):
    monkeypatch.setitem(globals(), "Pretend", More)
    monkeypatch.setitem(WORDS, "component.hue.config.error.cannot_connect", "Failed to connect")
    return pretend


async def test_a_device_that_was_not_found_is_said_so_before_anyone_is_asked_for_an_address(hass, console, model, more):
    mocked, flow = more("find")
    with mocked:
        setup = await run(hass, console)
        assert setup.ask["title"] == "Where is Philips Hue?" and setup.ask["text"].startswith("I looked on your network") and setup.ask["again"]
        # The optional password is offered while they're here; an optional nickname isn't worth anyone's time.
        assert [(f["name"], f["required"]) for f in setup.ask["fields"]] == [("host", True), ("password", False)]
        await answer(hass, console, setup, {"host": "192.0.2.9"})
    assert setup.status == "done" and flow.told == {"host": "192.0.2.9", "more": {"verify": True}}
    mocked, _ = more("nothing")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "stopped" and setup.result["why"] == wording.setup_none_found("Philips Hue")


async def test_a_stick_is_picked_when_there_is_one_and_asked_for_when_there_is_none(hass, console, model, more, monkeypatch):
    from homeassistant.components import usb

    ports = [usb.SerialDevice(device="/dev/ttyS0", serial_number=None, manufacturer=None, description=None)]  # the box's own, not a stick

    async def scan(hass):
        return ports

    monkeypatch.setattr(usb, "async_scan_serial_ports", scan)
    hass.config.components.add("usb")
    mocked, _ = more("stick")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "stopped" and "Plug it into a USB port" in setup.result["why"]
    ports.append(usb.USBDevice(device="/dev/ttyUSB0", vid="10C4", pid="EA60", serial_number="1", manufacturer="Nabu Casa", description="ZBT-2"))
    mocked, flow = more("stick")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "done" and flow.told == {"path": "/dev/ttyUSB0"}


async def test_when_the_usual_answer_fails_the_person_is_told_it_was_consoles_try(hass, console, model, more):
    mocked, _ = more("usual")
    with mocked:
        setup = await run(hass, console)
        assert setup.status == "yours" and setup.ask["error"] == "I tried the usual answer first, and it said: Failed to connect."
        await answer(hass, console, setup, {"url": "http://192.0.2.9:1"})
    assert setup.status == "done"


async def test_one_that_needs_a_server_says_so_instead_of_asking_for_its_address(hass, console, model, more, monkeypatch):
    """Matter, on a box without a Matter server: nobody at home knows an address to type."""
    mocked, _ = more("usual")
    monkeypatch.setitem(wording.SETUP_SERVER, "hue", "It needs a server.")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "stopped" and setup.result["why"] == "It needs a server." and setup.ask is None


async def test_the_way_its_maker_recommends_is_taken_without_asking_anyone(hass, console, model, more):
    mocked, flow = more("fork")
    with mocked:
        setup = await run(hass, console)
    assert setup.status == "done" and flow.told["way"] == "cloud" and model.calls == []
    assert setup.log[1]["text"] == "Chose “Link the account”."


async def test_a_brand_is_found_by_its_own_name_before_one_that_shares_its_setup(hass):
    service, _ = await connect.find(hass, "sonos")  # IKEA's speakers use the Sonos setup too
    assert (service.name, service.domain) == ("Sonos", "sonos")


# --- what a review of 0.25 found (2026-12-23): every one of these did the wrong thing once ---------------------


def pages(hass, monkeypatch, words, **steps):
    """A setup written for one test: its pages, and the words on them."""
    async def said(hass, language, category, integrations=None, config_flow=None):
        return {f"component.hue.{k}": v for k, v in words.items() if f"{category}." in f"{k}."}

    async def fine(hass, entry):
        return True

    mock_integration(hass, MockModule("hue", async_setup_entry=fine, async_unload_entry=fine))
    mock_platform(hass, "hue.config_flow", None)
    monkeypatch.setattr("custom_components.console.installer.async_get_translations", said)
    return mock_config_flow("hue", type("Flow", (config_entries.ConfigFlow,), steps))


@pytest.mark.parametrize("says", [
    "Privacy mode is enabled on Reolink device {host}. By pressing SUBMIT, the privacy mode will be disabled.",
    "This system has already been connected to Home Assistant. If you continue, the previously configured functions will be deleted.",
    "Your keys have been generated. Save them now before continuing!",
    "Do you want to set up {name} and erase its settings?",
    "",
])
async def test_a_page_that_does_more_than_set_up_is_never_pressed_for_anyone(hass, console, model, monkeypatch, says) -> None:
    did = []

    async def user(self, given=None):
        return self.async_show_form(step_id="careful", description_placeholders={"host": "10.0.0.9", "name": "Hue"})

    async def careful(self, given=None):
        did.append("pressed")
        return self.async_create_entry(title="x", data={})

    with pages(hass, monkeypatch, {"config.step.careful.description": says}, async_step_user=user, async_step_careful=careful):
        setup = await run(hass, console)
        assert setup.status == "yours" and setup.ask["kind"] == "do" and not did
        await answer(hass, console, setup, {})
    assert did == ["pressed"] and setup.status == "done"


@pytest.mark.parametrize("ways", [
    {"overwrite": "Overwrite the existing configuration", "keep": "Migrate configuration to new device"},
    {"auto": "Erase network settings (recommended)", "manual": "Set up manually"},
])
async def test_a_choice_that_undoes_something_is_the_persons_whatever_a_model_or_its_maker_says(hass, console, model, monkeypatch, ways) -> None:
    link(console)

    async def user(self, given=None):
        return self.async_show_menu(step_id="user", menu_options=list(ways))

    with pages(hass, monkeypatch, {f"config.step.user.menu_options.{k}": v for k, v in ways.items()}, async_step_user=user):
        setup = await run(hass, console)
    assert setup.status == "yours" and setup.ask["kind"] == "choose" and model.calls == []


async def test_choices_about_the_person_never_reach_a_model(hass, console, model, monkeypatch) -> None:
    link(console)
    secret_words = ("sam@example.com", "415 555 0100", "12 Elm St")

    async def user(self, given=None):
        if given is None:
            return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required("username"): str}))
        return self.async_show_form(step_id="which", data_schema=vol.Schema({
            vol.Required("mfa_method"): vol.In({"sms": "Text +1 415 555 0100", "email": "Email sam@example.com"}),
            vol.Required("home_type"): vol.In(["12 Elm St", "9 Oak Rd"])}))

    with pages(hass, monkeypatch, {}, async_step_user=user, async_step_which=user):
        setup = await run(hass, console)
        await answer(hass, console, setup, {"username": "sam"})
    assert setup.status == "yours" and [f["name"] for f in setup.ask["fields"]] == ["mfa_method", "home_type"]
    assert not any(word in json.dumps(model.calls) for word in secret_words)


async def test_a_key_is_known_by_its_label_too_and_hidden_as_it_is_typed(hass, console, model, monkeypatch) -> None:
    link(console)

    async def user(self, given=None):
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required("noise_psk"): str, vol.Required("thing"): str}))

    with pages(hass, monkeypatch, {"config.step.user.data.thing": "NPSSO token"}, async_step_user=user):
        setup = await run(hass, console)
    assert model.calls == [] and setup.ask["secret"] is True
    assert [f["kind"] for f in setup.ask["fields"]] == ["password", "password"]


async def test_stopping_while_a_page_is_on_its_way_leaves_nothing(hass, console, model, monkeypatch) -> None:
    gate = asyncio.Event()

    async def user(self, given=None):
        await gate.wait()
        return self.async_create_entry(title="x", data={})

    with pages(hass, monkeypatch, {}, async_step_user=user):
        setup = await console.installer.start("hue", "me", "en")
        await asyncio.sleep(0)
        console.installer.cancel(setup.id)
        gate.set()
        await hass.async_block_till_done()
    assert hass.config_entries.async_entries("hue") == [] and hass.config_entries.flow.async_progress_by_handler("hue") == []


async def test_a_sign_in_that_timed_out_waits_for_its_person_instead_of_starting_another(hass, console, model, monkeypatch) -> None:
    started = []

    async def user(self, given=None):
        started.append(1)
        return self.async_show_form(step_id="timeout")

    with pages(hass, monkeypatch, {"config.step.timeout.description": "The authentication process timed out. Please try again."},
               async_step_user=user, async_step_timeout=user):
        setup = await run(hass, console)
    assert setup.status == "yours" and len(started) == 1


async def test_going_round_in_circles_ends(hass, console, model, monkeypatch) -> None:
    async def user(self, given=None):
        return self.async_show_menu(step_id="user", menu_options=["user"])

    with pages(hass, monkeypatch, {}, async_step_user=user):
        setup = await run(hass, console)
    assert setup.status == "stopped" and hass.config_entries.flow.async_progress_by_handler("hue") == []


async def discovered(hass):
    return (await hass.config_entries.flow.async_init("hue", context={"source": config_entries.SOURCE_ZEROCONF}, data={}))["flow_id"]


async def test_waving_away_something_the_house_found_leaves_it_found(hass, console, model, monkeypatch, hass_ws_client, hass_read_only_access_token) -> None:
    async def zeroconf(self, info=None):
        self.context["title_placeholders"] = {"name": "Sam's bedroom bridge"}
        return self.async_show_form(step_id="link")

    with pages(hass, monkeypatch, {"config.step.link.description": "Press the button on the bridge."}, async_step_zeroconf=zeroconf, async_step_link=zeroconf):
        flow_id = await discovered(hass)
        setup = await run(hass, console, flow_id=flow_id)
        assert setup.status == "yours"
        console.installer.cancel(setup.id)
        assert [f["flow_id"] for f in hass.config_entries.flow.async_progress_by_handler("hue")] == [flow_id]
        for token, sees in ((None, 1), (hass_read_only_access_token, 0)):  # and only who manages the house is told about it
            client = await (hass_ws_client(hass, token) if token else hass_ws_client(hass))
            await client.send_json_auto_id({"type": "console/catalog"})
            assert len((await client.receive_json())["result"]["found"]) == sees


# --- hands: what a person does at the device, and when ----------------------------------------------------------

PAIR = "To pair with {name} ({host}), after submitting this form, press the pairing button on your bridge or processor."


class Bridge:
    """A bridge the way Home Assistant's Lutron setup talks to one: it hears its button only once the page was sent."""

    def __init__(self) -> None:
        self.asked, self.pressed, self.heard = 0, asyncio.Event(), True

    def pages(self) -> dict:
        bridge = self

        async def zeroconf(self, info=None):
            self.context["title_placeholders"] = {"name": "0123abcd", "host": "10.0.0.9"}
            return await self.async_step_link()

        async def link_(self, user_input=None):
            errors = {}
            if user_input is not None:
                bridge.asked += 1
                await bridge.pressed.wait()
                if bridge.heard:
                    return self.async_create_entry(title="Bridge", data={})
                bridge.pressed.clear()
                errors["base"] = "cannot_connect"
            return self.async_show_form(step_id="link", errors=errors, description_placeholders={"name": "0123abcd", "host": "10.0.0.9"})

        return {"async_step_zeroconf": zeroconf, "async_step_user": zeroconf, "async_step_link": link_}


def record_for_hue(**hands) -> dict:
    return {"format": 1, "integration": "hue", "tier": "vetted", "rev": 1, "setup": {"hands": [{"step": "link", **hands}]}, "proof": [{"has_entity": {"platform": "hue"}}]}


async def until(true) -> None:
    async with asyncio.timeout(5):
        while not true():
            await asyncio.sleep(0)


async def test_a_device_listens_before_anyone_is_told_to_press_it(hass, console, model, monkeypatch) -> None:
    """One thing at a time: get to it, tap Start, and only then the button."""
    console.adapters.vetted["hue"] = record_for_hue(when="during", ready="Stand by your bridge, then tap Start.", say="Press the small black button on the back now.")
    console.adapters.prove("hue")
    bridge, seen = Bridge(), []
    with pages(hass, monkeypatch, {"config.step.link.description": PAIR}, **bridge.pages()):
        setup = await run(hass, console)
        console.installer.follow(setup.id, seen.append)
        assert (setup.ask["kind"], setup.ask["title"], setup.ask["label"]) == ("do", "Stand by your bridge, then tap Start.", "Start")
        assert "black button" not in json.dumps(setup.view()) and bridge.asked == 0, "what to press waits until it would work"
        await console.installer.answer(setup.id, {})
        assert (setup.status, setup.ask["kind"], setup.ask["title"]) == ("yours", "wait", "Press the small black button on the back now.")
        await until(lambda: bridge.asked)
        await console.installer.answer(setup.id, {})  # a second tap sends nothing twice
        await asyncio.sleep(0)
        assert bridge.asked == 1 and setup.ask["kind"] == "wait"
        bridge.pressed.set()
        await until(lambda: setup.status == "working")
        assert setup.ask is None, "it was pressed: nothing is asked of them any more"
        await console.installer.settled(setup, 20)
    assert setup.status == "done"
    assert [view["ask"]["title"] for view in seen if view["ask"]] == ["Press the small black button on the back now."]


async def test_a_press_nobody_noticed_is_asked_for_again_in_the_same_order(hass, console, model, monkeypatch) -> None:
    console.adapters.vetted["hue"] = record_for_hue(when="during", ready="Stand by your bridge, then tap Start.", say="Press it now.")
    console.adapters.prove("hue")
    bridge = Bridge()
    bridge.heard = False
    with pages(hass, monkeypatch, {"config.step.link.description": PAIR, "config.error.cannot_connect": "Failed to connect"}, **bridge.pages()):
        setup = await run(hass, console)
        await console.installer.answer(setup.id, {})
        bridge.pressed.set()  # it gave up
        await until(lambda: (setup.ask or {}).get("kind") == "do")
        assert setup.ask["error"] == wording.SETUP_NOT_NOTICED and setup.ask["title"].startswith("Stand by") and setup.ask["label"] == "Start"
        bridge.heard = True
        await console.installer.answer(setup.id, {})
        assert setup.ask["title"] == "Press it now."
        bridge.pressed.set()
        await until(lambda: setup.status not in ("yours", "working"))
    assert setup.status == "done"


async def test_what_has_to_be_done_first_is_asked_for_first(hass, console, model, monkeypatch) -> None:
    console.adapters.vetted["hue"] = record_for_hue(when="before", say="Hold the power button until it blinks.")
    console.adapters.prove("hue")
    bridge = Bridge()
    with pages(hass, monkeypatch, {"config.step.link.description": PAIR}, **bridge.pages()):
        setup = await run(hass, console)
        assert (setup.ask["title"], setup.ask["label"], bridge.asked) == ("Hold the power button until it blinks.", wording.SETUP_DID_IT, 0)
        bridge.pressed.set()
        await answer(hass, console, setup, {})
    assert setup.status == "done"


@pytest.mark.parametrize(("says", "press"), [
    # Every page of Home Assistant's own that wants the hands after it was sent (all of them were read, 2026-12-31).
    (PAIR, "To pair with 0123abcd (10.0.0.9), press the pairing button on your bridge or processor."),
    ("Select **Submit**, then touch the right arrow on the router to register Freebox with Home Assistant.", "Touch the right arrow on the router to register Freebox with Home Assistant."),
    ("You must authorize it in Roon. After you select **Submit**, go to Roon and enable it.", "You must authorize it in Roon. Go to Roon and enable it."),
    ("After submitting, accept the popup on {name} within 30 seconds.", "Accept the popup on 0123abcd within 30 seconds."),
])  # fmt: skip
async def test_an_app_without_an_adapter_gets_the_order_from_its_own_words(hass, console, model, monkeypatch, says, press) -> None:
    bridge = Bridge()
    with pages(hass, monkeypatch, {"config.step.link.description": says}, **bridge.pages()):
        setup = await run(hass, console)
        assert setup.ask["label"] == "Start" and "Philips Hue" in setup.ask["title"] and bridge.asked == 0
        await console.installer.answer(setup.id, {})
        assert setup.ask["title"] == press
        console.installer.cancel(setup.id)


async def test_skipping_while_it_listens_adds_nothing_and_leaves_it_found(hass, console, model, monkeypatch) -> None:
    """Skip it now, and it can still be picked a minute later: nothing would find it a second time."""
    console.adapters.vetted["hue"] = record_for_hue(when="during", say="Press it now.")
    console.adapters.prove("hue")
    bridge = Bridge()
    with pages(hass, monkeypatch, {"config.step.link.description": PAIR}, **bridge.pages()):
        first = await discovered(hass)
        setup = await run(hass, console, flow_id=first)
        await console.installer.answer(setup.id, {})
        await until(lambda: bridge.asked)
        console.installer.cancel(setup.id)
        await until(lambda: hass.config_entries.flow.async_progress_by_handler("hue"))
        (again,) = hass.config_entries.flow.async_progress_by_handler("hue")
        assert again["flow_id"] != first and again["context"]["source"] == config_entries.SOURCE_ZEROCONF
        bridge.pressed.set()  # pressed after all: nobody is waiting for it now
        await hass.async_block_till_done()
        assert not hass.config_entries.async_entries("hue")
        setup = await run(hass, console, flow_id=again["flow_id"])
        await answer(hass, console, setup, {})
        await until(lambda: setup.status not in ("yours", "working"))
    assert setup.status == "done"


async def test_two_people_never_share_one_setup(hass, console, model, monkeypatch) -> None:
    async def zeroconf(self, info=None):
        return self.async_show_form(step_id="login", data_schema=vol.Schema({vol.Required("username"): str}))

    async def login(self, given=None):
        return self.async_show_form(step_id="which", data_schema=vol.Schema({vol.Required("account"): vol.In(["12 Elm St", "9 Oak Rd"])}))

    async def user(self, given=None):
        return self.async_abort(reason="cannot_connect")

    with pages(hass, monkeypatch, {}, async_step_zeroconf=zeroconf, async_step_login=login, async_step_which=login, async_step_user=user):
        flow_id = await discovered(hass)
        ann = await console.installer.start("hue", "ann", "en")
        await console.installer.settled(ann, 5)
        await answer(hass, console, ann, {"username": "ann"})
        for more in ({"flow_id": flow_id}, {}):
            bob = await console.installer.start("hue", "bob", "en", **more)
            await console.installer.settled(bob, 5)
            assert bob.status == "stopped" and "Elm" not in json.dumps(bob.view())
            console.installer.cancel(bob.id)
        assert ann.status == "yours" and ann.ask["fields"][0]["name"] == "account"
        console.installer.cancel(ann.id)  # she had typed into it, so the next person gets it from its first page
        await hass.async_block_till_done()
        (left,) = hass.config_entries.flow.async_progress_by_handler("hue")
        assert left["flow_id"] != flow_id and left["step_id"] == "login"


async def test_after_a_setup_breaks_it_can_be_tried_again(hass, console, model, monkeypatch) -> None:
    async def user(self, given=None):
        await self.async_set_unique_id("one")
        if given is None:
            return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required("username"): str}))
        raise RuntimeError("boom")

    with pages(hass, monkeypatch, {}, async_step_user=user):
        for _ in range(2):
            setup = await run(hass, console)
            assert setup.status == "yours"
            await answer(hass, console, setup, {"username": "sam"})
            assert setup.status == "stopped" and setup.result["broke"]
    assert hass.config_entries.flow.async_progress_by_handler("hue") == []


async def test_the_same_mistake_twice_is_asked_again_twice(hass, console, model, monkeypatch) -> None:
    async def user(self, given=None):
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required("username"): str, vol.Required("zones"): int}))

    turns = []
    with pages(hass, monkeypatch, {}, async_step_user=user):
        setup = await run(hass, console)
        for _ in range(2):
            await answer(hass, console, setup, {"username": "sam", "zones": "abc"})
            turns.append(setup.view()["turn"])
    assert setup.status == "yours" and len(set(turns)) == 2
