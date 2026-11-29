"""A member of the household (Kelsey: signed in, not an administrator) in Console's chat (CON-51).

The cloud agent works on her behalf with her own Home Assistant account: Sunrise's tools get her signed-in
context, so she switches what's exposed and reads it back, and a setup change is refused in words the
agent passes on plainly. These tests load the real Sunrise from a checkout (SUNRISE_REPO, or ../sunrise),
the way the household runs it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import loader
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.setup import async_setup_component

from custom_components.console import style as S

from .conftest import link
from .test_chat import chat
from .test_metrics import _sunrise


def _knows_members(root: Path) -> bool:
    """Sunrise with the member rule (sunrise#28, CON-51): before it, every write was refused for a member."""
    access = root / "custom_components" / "sunrise" / "access.py"
    return access.is_file() and 'MEMBER' in access.read_text()


@pytest.fixture
async def sunrise(hass, console, monkeypatch, tmp_path):
    """Sunrise set up beside Console, from its checkout."""
    root = _sunrise()
    if not _knows_members(root):
        pytest.skip(f"Sunrise at {root} predates the member rule (sunrise#28, CON-51)")
    monkeypatch.syspath_prepend(str(root))  # custom_components is a namespace package: Sunrise's folder joins Console's
    hass.data.pop(loader.DATA_CUSTOM_COMPONENTS, None)  # Home Assistant looks for custom integrations again
    hass.config.config_dir = str(tmp_path)  # Sunrise keeps its memory and history in the config folder
    entry = MockConfigEntry(domain="sunrise", title="Sunrise", unique_id="sunrise")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.runtime_data.act_cutoff = 1.5
    console.guard.apply()  # Console counts Sunrise's tools and keeps the AI switch in front of them
    return entry


@pytest.fixture
async def lamp(hass):
    """A real light (a template light: Home Assistant's own light entity and permission check), exposed to Assist."""
    assert await async_setup_component(hass, "template", {"template": [{"light": [{"name": "Living room lamp", "unique_id": "living_room_lamp", "turn_on": [], "turn_off": []}]}]})
    await hass.async_block_till_done()
    async_expose_entity(hass, "conversation", "light.living_room_lamp", True)
    assert hass.states.get("light.living_room_lamp").state != "on"
    return "light.living_room_lamp"


async def kelsey(hass):
    if not [u for u in await hass.auth.async_get_users() if not u.system_generated]:
        await hass.auth.async_create_user("Chris", group_ids=["system-admin"])  # the first person made is the owner
    user = await hass.auth.async_create_user("Kelsey Moore", group_ids=["system-users"])
    assert not user.is_admin
    refresh = await hass.auth.async_create_refresh_token(user, "https://example.com/")
    return user, hass.auth.async_create_access_token(refresh)


def tool_reply(call: dict) -> dict:
    """What the model was handed back for its last tool call."""
    message = call["messages"][-1]
    assert message["role"] == "tool"
    return json.loads(message["content"])


async def test_a_members_cloud_turn_switches_an_exposed_light_and_reads_it_back(hass, console, sunrise, lamp, model, hass_ws_client):
    link(console)
    user, token = await kelsey(hass)
    model.call_tool("sunrise__act", {"action": "light.turn_on", "entity_ids": [lamp]})
    client = await hass_ws_client(hass, token)
    _, events = await chat(hass, hass_ws_client, "make the living room cozy", client)

    # A plain command whose read-back is CHECKED is answered from the read-back, with no second model call.
    assert events[-1]["reply"] == "Done. Living room lamp is on." and not events[-1]["error"] and len(model.calls) == 1
    assert "Answered from the read-back" in [e.get("title") for e in events if e["kind"] == "step"]
    state = hass.states.get(lamp)
    assert state.state == "on" and state.context.user_id == user.id  # done as Kelsey, with her own account
    assert "The person asking is a member of the household" in model.calls[0]["messages"][0]["content"]
    assert any(t["function"]["name"] == "sunrise__act" for t in model.calls[0]["tools"])


async def test_a_setup_change_stays_an_administrators_and_is_said_plainly(hass, console, sunrise, lamp, model, hass_ws_client, hass_admin_user):
    link(console)
    _, token = await kelsey(hass)
    model.call_tool("sunrise__registry_edit", {"op": "rename", "target": lamp, "value": "Cozy lamp"})
    model.say("Renaming things needs the household's Home Assistant administrator. [[customization]]")
    client = await hass_ws_client(hass, token)
    _, events = await chat(hass, hass_ws_client, "rename the living room lamp to cozy lamp", client)

    said = tool_reply(model.calls[1])
    assert said["error"] is True and "administrator" in said["data"]["error"]
    assert hass.states.get(lamp).name == "Living room lamp"
    assert "needs an administrator, say in one plain sentence" in model.calls[0]["messages"][0]["content"]
    assert events[-1]["reply"] == "Renaming things needs the household's Home Assistant administrator."

    # The administrator's own turn does it.
    from .conftest import ask

    model.call_tool("sunrise__registry_edit", {"op": "rename", "target": lamp, "value": "Cozy lamp"})
    model.say("Renamed it Cozy lamp. [[customization]]")
    await ask(hass, "rename the living room lamp to cozy lamp", Context(user_id=hass_admin_user.id))
    assert tool_reply(model.calls[3])["error"] is False, tool_reply(model.calls[3])
    assert hass.states.get(lamp).name == "Cozy lamp"


async def test_the_weekly_style_run_writes_each_persons_own_note(hass, console, model, hass_owner_user, monkeypatch):
    """A member may write only her own note (Sunrise), so her run is told hers: reply-style-kelsey.md."""
    from .test_style import chat as said

    link(console)
    user, _ = await kelsey(hass)
    said(console, hass_owner_user.id, S.MIN_MESSAGES)
    said(console, user.id, S.MIN_MESSAGES)
    asked: dict[str | None, str] = {}

    async def converse(hass_, text, conversation_id, context, language=None, agent_id=None, **kw):
        asked[context.user_id] = text

    from homeassistant.components import conversation

    monkeypatch.setattr(conversation, "async_converse", converse)
    assert (await console.style.run())["people"] == 2
    assert "compare with reply-style.md and" in asked[hass_owner_user.id]
    assert "compare with reply-style-kelsey.md and" in asked[user.id]


async def test_a_members_tap_on_a_suggested_routine_is_refused_in_plain_words(hass, console, monkeypatch):
    """Trying a suggested routine changes the setup, which stays an administrator's: the chat never offers one to a
    member, and a tap that arrives anyway is told so plainly, without asking Sunrise."""
    from custom_components.console import suggestions, wording

    from .test_suggestions import CONFIG, _sunrise as fake_sunrise

    fake = fake_sunrise(hass, monkeypatch)
    fake.handle({"op": "suggest", "config": CONFIG}, None)
    await console.suggestions.reconcile()
    sid = console.suggestions.state["items"][0]["id"]
    user, _ = await kelsey(hass)
    assert all(c["id"] != sid for c in (await console.suggestions.listing(admin=False))["suggested"])
    calls = len(fake.calls)
    with pytest.raises(suggestions.Refused, match=wording.SUGGESTION_ADMIN_ONLY):
        await console.suggestions.tap(sid, user.id)
    assert len(fake.calls) == calls and fake.rows[sid]["on"] is False
