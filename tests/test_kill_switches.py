"""The two off switches: cloud access, and all AI."""

from __future__ import annotations

import pytest

from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import llm

from custom_components.console import wording

from .conftest import ask, link


async def turn(hass, entity_id: str, on: bool) -> None:
    await hass.services.async_call("switch", "turn_on" if on else "turn_off", {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done()


async def test_both_switches_are_on_until_someone_turns_one_off(hass, console):
    assert hass.states.get("switch.console_cloud_access").state == "on"
    assert hass.states.get("switch.console_ai").state == "on"


async def test_with_cloud_access_off_every_request_takes_the_local_path(hass, console, model, lights_off):
    link(console)
    await turn(hass, "switch.console_cloud_access", False)
    sensor = hass.states.get("sensor.console_cloud_agent")
    assert sensor.state == "cloud_off" and sensor.attributes["banner"] == wording.CLOUD_OFF
    await ask(hass, "turn off the kitchen light")
    assert len(lights_off) == 1
    assert await ask(hass, "what should I automate next in this house") == wording.CLOUD_OFF_REPLY
    assert model.calls == []  # not one model call
    assert console.summary()["by_route"] == {"local": 1, "flash_fast": 0, "flash": 0, "pro": 0, "fallback": 1, "other_agent": 0}

    await turn(hass, "switch.console_cloud_access", True)
    model.say("Back. [[other]]")
    assert await ask(hass, "are you there again") == "Back."


async def test_the_cloud_switch_leaves_other_agents_alone(hass, console):
    await turn(hass, "switch.console_cloud_access", False)
    context = llm.LLMContext(platform="mcp_server", context=Context(), language="en", assistant="conversation", device_id=None)
    instance = await llm.async_get_api(hass, "assist", context)
    assert instance.tools


async def test_with_ai_off_no_agent_can_use_the_houses_tools(hass, console, model, lights_off):
    link(console)
    await turn(hass, "switch.console_ai", False)
    sensor = hass.states.get("sensor.console_cloud_agent")
    assert sensor.state == "ai_off" and sensor.attributes["banner"] == wording.AI_OFF

    # Claude, through Home Assistant's MCP server, asks for an LLM API exactly like this.
    context = llm.LLMContext(platform="mcp_server", context=Context(), language="en", assistant="conversation", device_id=None)
    for api in llm.async_get_apis(hass):
        with pytest.raises(HomeAssistantError, match="AI is turned off for this house"):
            await llm.async_get_api(hass, api.id, context)

    assert await ask(hass, "what should I automate next in this house") == wording.AI_OFF_REPLY
    assert model.calls == []
    await ask(hass, "turn off the kitchen light")  # sentence matching isn't AI: it still works
    assert len(lights_off) == 1

    await turn(hass, "switch.console_ai", True)
    assert (await llm.async_get_api(hass, "assist", context)).tools


async def test_an_api_registered_later_is_guarded_too(hass, console):
    class Late(llm.API):
        async def async_get_api_instance(self, llm_context):
            return llm.APIInstance(api=self, api_prompt="", llm_context=llm_context, tools=[])

    await turn(hass, "switch.console_ai", False)
    llm.async_register_api(hass, Late(hass=hass, id="late", name="Late"))
    console.guard.apply()
    context = llm.LLMContext(platform="mcp_server", context=Context(), language="en", assistant=None, device_id=None)
    with pytest.raises(HomeAssistantError):
        await llm.async_get_api(hass, "late", context)


async def test_erasing_data_never_turns_ai_back_on(hass, console):
    await turn(hass, "switch.console_ai", False)
    await console.async_erase()
    assert console.switch("ai") is False and console.switch("cloud") is True


async def test_the_switches_survive_a_restart(hass, console):
    await turn(hass, "switch.console_cloud_access", False)
    await console.async_save_now()
    again = type(console)(hass)
    await again.async_load()
    assert again.switch("cloud") is False and again.switch("ai") is True


async def test_with_cloud_access_off_the_relay_is_refused(hass, console, hass_client):
    """The hub drops the tunnel when this switch goes off; a handover that still arrives is refused too."""
    await turn(hass, "switch.console_cloud_access", False)
    client = await hass_client()
    refused = await client.post("/api/console/relay/config", json={"plan": {"tier": "free"}})
    assert refused.status == 423 and console.key() is None
    status = await (await client.get("/api/console/relay/status")).json()
    assert status["switches"] == {"cloud": False, "ai": True, "updates": True, "metrics": True}


async def test_the_old_cloud_agent_switch_is_gone(hass, console):
    assert hass.states.get("switch.console_cloud_agent") is None


# --- only an administrator changes them (CON-54) ------------------------------------------------------

SWITCHES = ("switch.console_cloud_access", "switch.console_ai", "switch.console_updates", "switch.console_usage_details")


async def member(hass):
    """Kelsey: signed in to Home Assistant as a member (the "Users" group: full control of the house), not an administrator."""
    user = await hass.auth.async_create_user("Kelsey", group_ids=["system-users"])
    refresh = await hass.auth.async_create_refresh_token(user, "https://example.com/")
    return user, hass.auth.async_create_access_token(refresh)


async def test_a_member_cant_change_any_of_the_four_switches(hass, console, hass_admin_user):
    from custom_components.console.switch import AdminOnly

    kelsey, _ = await member(hass)
    for entity_id in SWITCHES:
        for service in ("turn_off", "toggle"):
            with pytest.raises(AdminOnly, match="Only a Home Assistant administrator"):
                await hass.services.async_call("switch", service, {"entity_id": entity_id}, blocking=True, context=Context(user_id=kelsey.id))
        assert hass.states.get(entity_id).state == "on", entity_id
    assert console.cloud_state() != "ai_off" and console.switch("metrics")

    # An administrator can, and an administrator's automation (nobody signed in, not a conversation) can.
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.console_ai"}, blocking=True, context=Context(user_id=hass_admin_user.id))
    assert console.cloud_state() == "ai_off"
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.console_ai"}, blocking=True, context=Context())
    assert console.switch("ai")


async def test_a_member_is_refused_from_home_assistants_own_pages_too(hass, console, hass_ws_client):
    _, token = await member(hass)
    client = await hass_ws_client(hass, token)
    for i, entity_id in enumerate(SWITCHES, 1):
        await client.send_json({"id": i, "type": "call_service", "domain": "switch", "service": "turn_off", "target": {"entity_id": entity_id}})
        answer = await client.receive_json()
        assert not answer["success"] and "Only a Home Assistant administrator" in answer["error"]["message"]
        assert hass.states.get(entity_id).state == "on"


async def test_the_switches_are_settings_never_offered_to_assist(hass, console):
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose
    from homeassistant.helpers import entity_registry as er

    for entity_id in SWITCHES:
        assert er.async_get(hass).async_get(entity_id).entity_category == "config"
        assert not async_should_expose(hass, "conversation", entity_id), entity_id
    assert "switch.console_cloud_access" not in await ask(hass, "what is on")


async def test_a_house_that_offered_them_to_assist_has_them_taken_back_once(hass, console):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity, async_should_expose

    for entity_id in SWITCHES:
        async_expose_entity(hass, "conversation", entity_id, True)  # what 0.16 left behind
    console.data["switches_unexposed"] = False
    entry = hass.config_entries.async_entries("console")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert not any(async_should_expose(hass, "conversation", e) for e in SWITCHES)

    # An administrator who offers one again on purpose is left alone at the next start.
    async_expose_entity(hass, "conversation", "switch.console_updates", True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert async_should_expose(hass, "conversation", "switch.console_updates")


async def test_even_offered_to_assist_a_voice_speaker_or_a_member_cant_switch_them(hass, console, hass_admin_user):
    """An administrator offered them to Assist again: a voice speaker (nobody signed in) and a member still can't
    switch them through Console's agent; the administrator can."""
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    for entity_id in SWITCHES:
        async_expose_entity(hass, "conversation", entity_id, True)
    kelsey, _ = await member(hass)
    await ask(hass, "turn off cloud access")  # a speaker
    await ask(hass, "turn off usage details sent to console", Context(user_id=kelsey.id))  # the audit's sentence
    await ask(hass, "turn off ai in this house", Context(user_id=kelsey.id))
    assert all(hass.states.get(e).state == "on" for e in SWITCHES)
    assert console.asking == set()  # the turn's mark goes with the turn

    await ask(hass, "turn off updates from console's site", Context(user_id=hass_admin_user.id))
    assert hass.states.get("switch.console_updates").state == "off"


async def test_a_member_cant_rebuild_the_home_dashboard_or_start_a_suggestions_run(hass, console, hass_admin_user):
    from homeassistant.exceptions import Unauthorized

    kelsey, _ = await member(hass)
    for service in ("rebuild_dashboard", "suggest_routines"):
        with pytest.raises(Unauthorized):
            await hass.services.async_call("console", service, {}, blocking=True, context=Context(user_id=kelsey.id))
    await hass.services.async_call("console", "rebuild_dashboard", {"force": True}, blocking=True, context=Context(user_id=hass_admin_user.id))


async def test_settings_tell_a_member_only_an_administrator_changes_them(hass, console, hass_ws_client):
    _, token = await member(hass)
    client = await hass_ws_client(hass, token)
    await client.send_json({"id": 1, "type": "console/status"})
    shown = (await client.receive_json())["result"]
    assert shown["is_admin"] is False and shown["words"]["switches"] == wording.SWITCHES_PAGE
    commands = ({"type": "console/metrics/set", "on": False}, {"type": "console/features/set", "feature": "agent", "on": False},
                {"type": "console/support/set", "on": True}, {"type": "console/update/now"}, {"type": "console/relink"})
    for i, command in enumerate(commands, 2):
        await client.send_json({"id": i, **command})
        refused = await client.receive_json()
        assert not refused["success"] and refused["error"]["code"] == "unauthorized", command
    assert console.switch("metrics") and console.feature("agent")
