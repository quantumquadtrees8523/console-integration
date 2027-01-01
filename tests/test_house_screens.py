"""The house's own screens: the Home dashboard, learned sentences, and what the house knows about you."""

from __future__ import annotations

import time

from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.components import frontend
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.helpers import llm

from custom_components.console import dashboard, wording
from custom_components.console.learned import LEARN_AFTER, normalize

from .conftest import ask, link


async def test_the_home_dashboard_is_built_from_the_house_and_made_the_default(hass, console):
    hass.states.async_set("light.desk", "on", {"friendly_name": "Desk lamp"})
    hass.states.async_set("light.hidden", "on", {"friendly_name": "Not exposed"})
    hass.states.async_set("media_player.kitchen", "idle", {"friendly_name": "Kitchen speaker"})
    async_expose_entity(hass, "conversation", "light.desk", True)
    async_expose_entity(hass, "conversation", "light.hidden", False)
    async_expose_entity(hass, "conversation", "media_player.kitchen", True)
    done = await dashboard.ensure(hass, console)
    assert done["ok"] and done["did"] in ("created", "rebuilt") and done["url"] == "/console-home"
    config = await hass.data[LOVELACE_DATA].dashboards["console-home"].async_load(False)
    talk, view = config["views"][:2]
    # The first screen is the chat with talking built in, and nothing else (owner, 2026-12-23).
    assert talk["type"] == "panel" and [c["type"] for c in talk["cards"]] == ["custom:console-chat-card"] and talk["cards"][0]["front"] is True
    assert "light.kitchen" in talk["cards"][0]["lights"] and view["path"] == "house"
    assert talk["theme"] == view["theme"] == "Console"
    cards = {c["type"].removeprefix("custom:console-").removesuffix("-card"): c for s in view["sections"] for c in s["cards"]}
    assert [c for c in cards if c != "button"] == ["greeting", "lights", "speakers", "off-switches"]  # no card for what the house doesn't have
    assert [s["entity"] for s in cards["off-switches"]["switches"]] == ["switch.console_cloud_access", "switch.console_ai"]
    assert all(s["name"] and s["on"] and s["off"] for s in cards["off-switches"]["switches"])
    shown = [e for room in cards["lights"]["rooms"] for e in room["entities"]]
    assert "light.desk" in shown and "light.kitchen" in shown and "light.hidden" not in shown
    assert cards["greeting"]["lights"] == sorted(shown)
    assert cards["speakers"]["rooms"] == [{"name": "No room yet", "entities": ["media_player.kitchen"]}]
    assert dashboard.check(hass, config)["ok"]  # every card it names has its dashboard resource
    system = await frontend.async_system_store(hass)
    assert system.data["core"]["default_panel"] == "console-home"
    assert dashboard.build(hass) == dashboard.build(hass)  # the same house gives the same dashboard


async def test_a_hand_edited_dashboard_is_left_alone_until_asked(hass, console):
    await dashboard.ensure(hass, console)
    board = hass.data[LOVELACE_DATA].dashboards["console-home"]
    await board.async_save({"views": [{"title": "Mine", "cards": []}]})
    hass.states.async_set("light.new", "on", {"friendly_name": "New lamp"})
    async_expose_entity(hass, "conversation", "light.new", True)
    assert (await dashboard.ensure(hass, console))["did"].startswith("left alone")
    assert (await board.async_load(False))["views"][0]["title"] == "Mine"
    assert (await dashboard.ensure(hass, console, force=True))["did"] == "rebuilt"
    assert (await board.async_load(False))["views"][0]["title"] == "Console"


async def test_only_the_people_who_can_add_things_are_shown_where_to(hass, console, hass_admin_user, hass_read_only_user):
    """Someone who was invited uses the house; a tab where every tap is refused is no use to them."""
    await dashboard.ensure(hass, console)
    board = hass.data[LOVELACE_DATA].dashboards["console-home"]

    async def shown_to() -> set[str]:
        views = {v["path"]: v for v in (await board.async_load(False))["views"]}
        assert not [path for path, view in views.items() if path != "add" and "visible" in view]
        return {one["user"] for one in views["add"]["visible"]}

    before = await shown_to()
    assert hass_admin_user.id in before and hass_read_only_user.id not in before
    kim = await hass.auth.async_create_user("Kim", group_ids=["system-users"])
    await hass.async_block_till_done()
    assert await shown_to() == before
    await hass.auth.async_update_user(kim, group_ids=["system-admin"])
    await hass.async_block_till_done()
    assert await shown_to() == before | {kim.id}
    await hass.auth.async_remove_user(kim)
    await hass.async_block_till_done()
    assert await shown_to() == before


async def test_a_new_device_appears_on_an_untouched_dashboard(hass, console):
    await dashboard.ensure(hass, console)
    hass.states.async_set("light.new", "on", {"friendly_name": "New lamp"})
    async_expose_entity(hass, "conversation", "light.new", True)
    assert (await dashboard.ensure(hass, console))["did"] == "rebuilt"


class _Act(llm.Tool):
    """Sunrise's act, as far as the agent can tell: does the action and says CHECKED."""

    name = "act"
    description = "Do something and check it"

    async def async_call(self, hass, tool_input, llm_context):
        args = tool_input.tool_args
        domain, _, service = args["action"].partition(".")
        await hass.services.async_call(domain, service, {"entity_id": args["entity_ids"], **args.get("data", {})}, blocking=True)
        rows = [{"id": e, "name": "Kitchen light", "result": "CHECKED", "now": "off"} for e in args["entity_ids"]]
        return llm.ToolResult(data={"results": rows}, error=False) if hasattr(llm, "ToolResult") else {"results": rows}


class _Sunrise(llm.API):
    def __init__(self, hass):
        super().__init__(hass=hass, id="sunrise", name="Sunrise")

    async def async_get_api_instance(self, llm_context):
        return llm.APIInstance(api=self, api_prompt="Sunrise's rules.", llm_context=llm_context, tools=[_Act()])


async def test_a_sentence_said_three_times_is_learned_and_then_runs_at_home(hass, console, model):
    link(console)
    llm.async_register_api(hass, _Sunrise(hass))
    off = async_mock_service(hass, "light", "turn_off")
    said = "Make the kitchen go dark, please!"
    for time_said in range(1, LEARN_AFTER + 1):
        model.call_tool("sunrise__act", {"action": "light.turn_off", "entity_ids": ["light.kitchen"]}, f"call_{time_said}")
        reply = await ask(hass, said)
        assert reply.startswith("Done. Kitchen light is off.")
        assert (wording.LEARNED in reply) == (time_said == LEARN_AFTER)
    assert len(model.calls) == LEARN_AFTER and len(off) == LEARN_AFTER
    assert "Kitchen light | on | light.kitchen" in model.calls[0]["messages"][0]["content"]  # the model had the ids
    learned = console.data["learned"]
    assert [item["sentence"] for item in learned] == [normalize(said)] == ["make the kitchen go dark please"]
    assert console.data["phrases"] == {}

    reply = await ask(hass, said)  # the fourth time: no model call
    assert len(model.calls) == LEARN_AFTER and len(off) == LEARN_AFTER + 1
    assert reply == "Done. Kitchen light."
    assert console.summary()["by_route"]["local"] == 1 and learned[0]["uses"] == 1

    assert console.learned.forget(learned[0]["id"]) is True
    model.call_tool("sunrise__act", {"action": "light.turn_off", "entity_ids": ["light.kitchen"]}, "call_9")
    await ask(hass, said)
    assert len(model.calls) == LEARN_AFTER + 1  # forgotten: back to the cloud agent


async def test_only_a_hash_is_kept_until_a_sentence_is_learned(hass, console, model):
    link(console)
    llm.async_register_api(hass, _Sunrise(hass))
    async_mock_service(hass, "light", "turn_off")
    model.call_tool("sunrise__act", {"action": "light.turn_off", "entity_ids": ["light.kitchen"]})
    await ask(hass, "Make the kitchen go dark, please!")
    import json

    kept = json.dumps(console.data)
    assert "go dark" not in kept and len(console.data["phrases"]) == 1


async def test_locks_are_never_learned(hass, console):
    class Call:
        tool_name = "act"
        tool_args = {"action": "lock.unlock", "entity_ids": ["lock.front_door"]}

    for _ in range(LEARN_AFTER + 1):
        assert console.learned.observe("unlock the front door", [Call()], [{"name": "Front door"}]) is None
    assert console.data["learned"] == [] and console.data["phrases"] == {}


async def test_what_the_house_knows_lists_presence_learned_and_the_summary(hass, console, hass_ws_client):
    hass.states.async_set("person.surya", "home", {"friendly_name": "Surya"})
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "console/knows"})
    result = (await ws.receive_json())["result"]
    assert result["presence"][0]["name"] == "Surya" and result["presence"][0]["state"] == "home"
    assert result["sunrise"] is False and result["memory"] == [] and result["learned"] == []
    assert result["usage"]["turns"] == 0 and result["assist_runs"] == 0


async def test_changing_what_the_house_knows_needs_an_administrator(hass, console, hass_ws_client, hass_read_only_access_token):
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    for n, command in enumerate(
        (
            {"type": "console/learned/forget", "sentence_id": "x"},
            {"type": "console/memory/delete", "name": "house.md"},
            {"type": "console/assist/clear"},
            {"type": "console/dashboard/rebuild"},
        ),
        start=1,
    ):
        await ws.send_json({"id": n, **command})
        answer = await ws.receive_json()
        assert answer["success"] is False and answer["error"]["code"] == "unauthorized"


async def test_another_agents_tool_calls_are_counted_as_its_turns(hass, console):
    """Claude, through the MCP server, uses Sunrise's tools: Console counts bursts of them as turns."""
    now = time.time()
    calls = [
        {"ts": now + 1, "tool": "house_map", "args": {}, "error": False},
        {"ts": now + 5, "tool": "act", "args": {"action": "light.turn_off"}, "error": False},
        {"ts": now + 400, "tool": "diagnose_device", "args": {}, "error": True},
    ]
    console.others._calls = lambda: calls
    console.others.mark_own(now + 4.5, now + 5.5)  # the act was Console's own turn
    assert console.others.scan(now + 600) == 2
    month = console.summary()
    assert month["by_agent"] == {"other_agents": 2} and month["by_route"]["other_agent"] == 2
    assert month["by_category"]["status"] == 1 and month["by_category"]["troubleshooting"] == 1
    assert month["ok"] == 1 and month["failed"] == 1
    assert console.others.scan(now + 700) == 0


async def test_the_home_dashboard_groups_by_room_and_gives_each_kind_its_card(hass, console):
    from homeassistant.helpers import area_registry as ar, entity_registry as er

    office = ar.async_get(hass).async_create("Office")
    registry = er.async_get(hass)
    for domain, name in (("light", "lamp"), ("lock", "front"), ("cover", "shade"), ("climate", "hall"), ("scene", "movie")):
        entry = registry.async_get_or_create(domain, "test", name, suggested_object_id=name)
        if domain == "light":
            registry.async_update_entity(entry.entity_id, area_id=office.id)
        hass.states.async_set(entry.entity_id, "on", {"friendly_name": name.title()})
        async_expose_entity(hass, "conversation", entry.entity_id, True)
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    hass.states.async_set("weather.home", "cloudy", {"temperature": 53})
    view = dashboard.build(hass)["views"][1]
    cards = {c["type"].removeprefix("custom:console-").removesuffix("-card"): c for s in view["sections"] for c in s["cards"]}
    assert [c for c in cards if c != "button"] == ["greeting", "scenes", "lights", "climate", "things", "off-switches"]
    assert {"name": "Office", "entities": ["light.lamp"]} in cards["lights"]["rooms"]
    assert cards["lights"]["rooms"][-1]["name"] == "No room yet"
    assert cards["greeting"]["people"] == ["person.sam"] and cards["greeting"]["weather"] == "weather.home" and cards["greeting"]["locks"] == ["lock.front"]
    assert cards["things"]["entities"][:2] == ["lock.front", "cover.shade"] and cards["climate"]["entities"] == ["climate.hall"]
    assert cards["scenes"]["entities"] == ["scene.movie"]


async def test_consoles_theme_is_there_and_comes_back_after_a_reload(hass, console):
    from homeassistant.components.frontend import DATA_THEMES
    from homeassistant.const import EVENT_THEMES_UPDATED

    from custom_components.console import theme

    assert set(hass.data[DATA_THEMES][theme.NAME]["modes"]) == {"light", "dark"}
    frontend.THEME_SCHEMA(hass.data[DATA_THEMES][theme.NAME])  # Home Assistant's own check of a theme
    hass.data[DATA_THEMES] = {}  # what a reload of themes from YAML does
    hass.bus.async_fire(EVENT_THEMES_UPDATED)
    await hass.async_block_till_done()
    assert theme.NAME in hass.data[DATA_THEMES]


async def test_the_home_cards_and_their_fonts_are_served_from_the_box(hass, console, hass_client):
    client = await hass_client()
    urls = dashboard._resource_urls(hass)
    assert any(u.startswith("/console_static/") and u.endswith("/console.js") for u in urls) and any("console-chat-card.js" in u for u in urls)
    cards = await (await client.get("/console_static/console.js")).text()
    for tag in ("greeting", "scenes", "lights", "speakers", "climate", "things", "off-switches"):
        assert f'register("console-{tag}-card"' in cards
    look = await (await client.get("/console_static/console-hearth.js")).text()
    assert "http://" not in look and "https://" not in look  # nothing is fetched from anywhere else
    for font in ("fraunces-latin-opsz-normal", "fraunces-latin-opsz-italic", "figtree-latin-wght-normal"):
        assert f"fonts/{font}.woff2" in look
        assert (await client.get(f"/console_static/fonts/{font}.woff2")).status == 200


async def test_home_is_the_one_menu_with_the_other_screens_one_tap_behind(hass, console, hass_client):
    config = dashboard.build(hass)
    assert [v["path"] for v in config["views"]] == [path for path in dashboard.OWN_VIEWS if path != "console-music"]  # a house without music
    assert [v["title"] for v in config["views"] if not v.get("subview")] == ["Console", "Home", "Add", "Console settings"]
    behind = [v for v in config["views"] if v.get("subview")]
    ways = [c["tap_action"]["navigation_path"] for s in config["views"][1]["sections"] for c in s["cards"] if c["type"] == "button"]
    assert ways == [f"/console-home/{v['path']}" for v in behind]  # every other screen can be reached, and left again
    assert all(v["back_path"] == "/console-home/house" for v in behind)
    kinds = [[c["type"] for s in v["sections"] for c in s["cards"]] for v in behind]
    assert kinds == [
        ["custom:console-ask-card", "custom:console-devices-card"],
        ["custom:console-ask-card", "custom:console-routines-card"],
        ["custom:console-notifications-card"],
    ]
    assert all(v["theme"] == "Console" for v in config["views"])
    assert dashboard.check(hass, config)["ok"]
    assert config["views"][2]["cards"] == [{"type": "custom:console-add-card"}]
    assert config["views"][3]["cards"] == [{"type": "custom:console-settings-card"}] and "visible" not in config["views"][3]  # everyone has a profile
    client = await hass_client()
    cards = await (await client.get("/console_static/console.js")).text()
    assert 'import "./console-screens.js"' in cards and 'import "./console-add.js"' in cards and 'import "./console-tabs.js"' in cards
    tabs = await (await client.get("/console_static/console-tabs.js")).text()
    assert 'register("console-settings-card"' in tabs and 'register("console-music-card"' in tabs
    assert 'register("console-add-card"' in await (await client.get("/console_static/console-add.js")).text()
    screens = await (await client.get("/console_static/console-screens.js")).text()
    for tag in ("ask", "devices", "routines", "notifications"):
        assert f'register("console-{tag}-card"' in screens


async def test_both_screens_name_the_home_and_lead_to_the_others(hass, console, hass_client):
    """Owner, 2026-12-24: "simply switch between profiles for different homes", and Console's page of them
    never buried. Which homes someone has is the site's to know: the house is never asked, and never told."""
    client = await hass_client()
    chat = await (await client.get("/console_static/console-chat-card.js")).text()
    cards = await (await client.get("/console_static/console.js")).text()
    homes = await (await client.get("/console_static/console-homes.js")).text()
    for screen in (chat, cards):
        assert 'import "./console-homes.js"' in screen and "<console-homes></console-homes>" in screen
    assert 'this._front ? "<console-homes></console-homes>"' in chat  # a chat card on someone's own dashboard has no such bar
    assert "location.origin === this._site" in homes  # only the site itself is asked, never another address
    assert 'form.action = "/_console/switch"' in homes  # its answer clears this house's sign-in before the next opens
    assert 'callWS({ type: "console/status" })' in homes and homes.count("callWS(") == 1


async def test_console_settings_is_in_one_menu_and_never_out_of_reach(hass, console):
    """In the tabs, and not in the sidebar too. A Home somebody edited, without the tab, keeps the page in the sidebar
    and at its own address until it's rebuilt."""
    from homeassistant.components import frontend
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    def page():
        return hass.data[frontend.DATA_PANELS]["console"]

    board = hass.data[LOVELACE_DATA].dashboards[dashboard.URL_PATH]
    await dashboard.ensure(hass, console, force=True)
    assert not page().show_in_sidebar and page().config["tab"] == "/console-home/console-settings"
    assert page().sidebar_title == "Console settings" and page().config["_panel_custom"]["name"] == "console-panel" and not page().require_admin

    await board.async_save({"views": [{"title": "Mine", "path": "home", "cards": []}]})
    await hass.async_block_till_done()
    assert page().show_in_sidebar and "tab" not in page().config  # at once, not at the next start

    await dashboard.ensure(hass, console, force=True)
    assert not page().show_in_sidebar and page().config["tab"] == "/console-home/console-settings"


async def test_a_rebuild_keeps_a_tab_someone_added(hass, console):
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    board = hass.data[LOVELACE_DATA].dashboards[dashboard.URL_PATH]
    mine = {"type": "sections", "title": "On / Off", "path": "on-off", "sections": []}
    await board.async_save({"views": [{"title": "Home", "path": "home", "cards": []}, mine]})
    assert (await dashboard.ensure(hass, console))["did"].startswith("left alone")  # edited by hand: not touched by itself
    assert (await dashboard.ensure(hass, console, force=True))["did"] == "rebuilt"
    views = (await board.async_load(False))["views"]
    assert [v["path"] for v in views] == [*(path for path in dashboard.OWN_VIEWS if path != "console-music"), "on-off"] and views[-1] == mine
    assert views[0]["type"] == "panel" and views[1]["sections"]  # Console's own Home is the fresh one
    assert (await dashboard.ensure(hass, console))["did"] == "unchanged"  # and it now counts as Console's, tab and all
