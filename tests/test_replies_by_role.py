"""Replies fit who is asking (CON-60): someone signed in who isn't a Home Assistant administrator (Kelsey) is never
told about Claude, Claude Code or Home Assistant pages she can't open. The builder's replies are as they were."""

from __future__ import annotations

from homeassistant.core import Context

from custom_components.console import wording

from .conftest import ask, link
from .test_chat import chat, titles


async def household(hass):
    """Chris, the owner and administrator, and Kelsey, a member, with her token for the chat card."""
    chris = await hass.auth.async_create_user("Chris", group_ids=["system-admin"])
    kelsey = await hass.auth.async_create_user("Kelsey", group_ids=["system-users"])
    for user in await hass.auth.async_get_users():
        user.is_owner = user.id == chris.id  # Chris set the house up
    assert not kelsey.is_admin
    refresh = await hass.auth.async_create_refresh_token(kelsey, "https://example.com/")
    return chris, kelsey, hass.auth.async_create_access_token(refresh)


HANDOFF = {
    "asked": "Fix the Wi-Fi channel on my router",
    "why": "it needs the router's own settings page",
    "found": "Kitchen Ceiling 1 drops off 2.4 GHz every few hours",
    "next": "Open the router's page and move 2.4 GHz to channel 1, 6 or 11.",
}


async def test_a_handoff_in_a_members_chat_names_the_administrator_and_has_nothing_to_paste(hass, console, model, hass_ws_client):
    link(console)
    _, _, token = await household(hass)
    model.call_tool("console_handoff", HANDOFF)
    _, events = await chat(hass, hass_ws_client, "can you change my router's wifi channel", await hass_ws_client(hass, token))
    reply = events[-1]["reply"]
    assert reply == (
        "I can't do that from this chat (it needs the router's own settings page). Chris, the household's Home Assistant "
        "administrator, can do it from a computer at home: ask them, and say what you asked me for."
    )
    assert "Claude" not in reply and "```" not in reply and "Settings" not in reply
    assert "Handed to the household's administrator" in titles(events) and "Handed to Claude Code" not in titles(events)
    assert len(model.calls) == 1


async def test_the_builder_still_gets_the_block_to_paste(hass, console, model):
    link(console)
    chris, _, _ = await household(hass)
    model.call_tool("console_handoff", HANDOFF)
    reply = await ask(hass, "can you change my router's wifi channel", Context(user_id=chris.id))
    assert "Claude Code can." in reply and "```text" in reply


async def test_over_the_allowance_a_member_isnt_told_about_claude(hass, console, model):
    link(console, cap=0.05)
    console.add_spend(0.05)
    chris, kelsey, _ = await household(hass)
    member = await ask(hass, "what should I automate next in this house", Context(user_id=kelsey.id))
    assert member == wording.OVER_LIMIT_REPLY_MEMBER and "Claude" not in member
    assert await ask(hass, "what should I automate next in this house", Context(user_id=chris.id)) == wording.OVER_LIMIT_REPLY
    assert model.calls == []


async def test_the_agent_is_told_who_it_is_answering(hass, console, model):
    """In a member's turn the agent hears not to send her to Settings pages or mention Claude (Sunrise's own rule
    for something not exposed points to Settings > Voice assistants > Expose); in the builder's turn it doesn't."""
    link(console)
    chris, kelsey, _ = await household(hass)
    model.say("I can't see a porch light. [[control]]")
    await ask(hass, "is the porch light exposed somewhere", Context(user_id=kelsey.id))
    assert wording.MEMBER_TURN in model.calls[0]["messages"][0]["content"]
    model.say("It isn't exposed. [[control]]")
    await ask(hass, "is the porch light exposed somewhere", Context(user_id=chris.id))
    assert wording.MEMBER_TURN not in model.calls[1]["messages"][0]["content"]
