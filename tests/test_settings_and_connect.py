"""Changing Console by asking it, and connecting something new by asking for it (preferences.py, connect.py)."""

from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser, async_mock_service

from homeassistant.core import Context

from custom_components.console import about, connect, features, openrouter, preferences, wording
from custom_components.console.conversation import with_links
from custom_components.console.const import MODEL_FLASH, MODEL_PRO, PATH_CHAT, PATH_VOICE
from custom_components.console.state import PATH

from .conftest import ask, link

HARD = "which lights did we leave on downstairs and should I worry"


async def test_think_harder_is_a_thing_you_can_say(hass, console, model, hass_admin_user):
    link(console)
    me = Context(user_id=hass_admin_user.id)
    model.call_tool("console__settings", {"op": "set", "setting": "thinking", "value": "more"})
    model.say("I'll think longer from now on. Ask for the usual any time. [[customization]]")
    await ask(hass, "please think harder about things", me)
    told = model.calls[1]["messages"][-1]["content"]
    assert '"was":"usual"' in told and '"now":"more"' in told and "costs a few times as much" in told  # it can say what that means
    model.say("Two. [[status]]")
    await ask(hass, HARD, me)
    assert (model.calls[-1]["model"], model.calls[-1]["effort"]) == (MODEL_FLASH, "high")

    preferences.change(console, "thinking", "most")
    model.say("Two. [[status]]")
    await ask(hass, HARD, me)
    assert (model.calls[-1]["model"], model.calls[-1]["effort"]) == (MODEL_PRO, "high")
    assert "console_escalate" not in [t["function"]["name"] for t in model.calls[-1]["tools"]]  # nothing stronger to hand to
    assert console.summary()["by_route"]["pro"] == 1

    model.say("There's no fountain. [[control]]")
    await ask(hass, "turn on the fountain", me)
    assert (model.calls[-1]["model"], model.calls[-1]["effort"]) == (MODEL_FLASH, "none")  # a plain command stays instant

    model.fail(openrouter.ModelError("timeout"))  # and when the strongest start fails, the request is tried once more
    model.say("Two. [[status]]")
    assert await ask(hass, HARD, me) == "Two."


async def test_the_most_thinking_needs_the_stronger_model_and_never_brings_it_back(hass, console):
    preferences.change(console, "thinking", "most")
    features.set_on(console, features.PRO, False)
    assert preferences.thinking(console) == (MODEL_FLASH, "high")  # switched off stays off
    preferences.change(console, "thinking", "usual")
    try:
        preferences.change(console, "thinking", "most")
        raise AssertionError("it chose a model that is switched off")
    except preferences.Refused as error:
        assert str(error) == wording.SETTINGS_NO_STRONGER


async def test_only_an_administrator_changes_console_by_asking(hass, console, model, hass_read_only_user):
    link(console)
    for context in (Context(user_id=hass_read_only_user.id), Context()):  # a member, and nobody signed in
        for tool, args in (("settings", {"op": "set", "setting": "thinking", "value": "most"}), ("connect", {"what": "Ring"})):
            model.call_tool(f"console__{tool}", args)
            model.say("Only an administrator can do that. [[other]]")
            await ask(hass, "could you change how this works for me", context)
            assert wording.SETTINGS_ADMIN in model.calls[-1]["messages"][-1]["content"]
    assert preferences.level(console) == "usual"


async def test_the_chat_can_never_reach_the_off_switches_itself_or_support_mode(hass, console):
    assert set(wording.SETTINGS) == {preferences.THINKING, preferences.QUIET, *preferences.SWITCHES}
    assert features.AGENT not in preferences.SWITCHES.values()
    for setting in ("cloud", "ai", "agent", "support", "support_mode", "updates"):
        try:
            preferences.change(console, setting, "off")
            raise AssertionError(f"{setting} was changed")
        except preferences.Refused as error:
            assert "no setting called" in str(error)
    assert console.switch("cloud") and console.switch("ai") and console.feature(features.AGENT) and not console.support.on()


async def test_quiet_hours_and_features_are_set_in_words(hass, console):
    was = preferences.value(console, "quiet_hours")
    assert preferences.change(console, "quiet_hours", "21:30 to 8").now == "21:30-08:00" and was == "22:00-07:00"
    assert console.nudges.state["quiet"] == ["21:30", "08:00"] and len(console.nudges._stop) == 5  # still listening, once
    assert preferences.change(console, "quiet_hours", "off").now == "off"
    for bad in ("late", "25:00-07:00", "22:75-07:00"):
        try:
            preferences.change(console, "quiet_hours", bad)
            raise AssertionError(bad)
        except preferences.Refused as error:
            assert str(error) == wording.SETTINGS_HOURS
    assert preferences.change(console, "suggested_routines", "OFF").now == "off" and not features.is_on(console, features.WEEKLY)
    assert {row["setting"] for row in preferences.listing(console)} == set(wording.SETTINGS)


async def test_the_settings_page_changes_the_same_settings(hass, console, hass_ws_client, hass_read_only_access_token):
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "console/settings/set", "setting": "thinking", "value": "more"})
    assert (await client.receive_json())["result"] == {"setting": "thinking", "was": "usual", "now": "more"}
    await client.send_json({"id": 2, "type": "console/features"})
    assert (await client.receive_json())["result"]["settings"][0]["now"] == "more"
    await client.send_json({"id": 3, "type": "console/settings/set", "setting": "quiet_hours", "value": "whenever"})
    assert (await client.receive_json())["error"]["message"] == wording.SETTINGS_HOURS
    member = await hass_ws_client(hass, hass_read_only_access_token)
    await member.send_json({"id": 1, "type": "console/settings/set", "setting": "thinking", "value": "most"})
    assert (await member.receive_json())["success"] is False and preferences.level(console) == "more"


def _phone(hass, user, name: str) -> list:
    MockConfigEntry(domain="mobile_app", title=name, data={"device_name": name, "user_id": user.id}).add_to_hass(hass)
    return async_mock_service(hass, "notify", "mobile_app_" + name.lower().replace(" ", "_"))


async def test_connect_puts_a_button_in_the_chat_and_the_link_on_the_askers_own_phone(hass, console, model, hass_admin_user):
    link(console)
    mine, theirs = _phone(hass, hass_admin_user, "My phone"), _phone(hass, MockUser().add_to_hass(hass), "Someone else")
    model.call_tool("console__connect", {"what": "ring"})
    model.say("Tap the button to sign in to Ring. I sent it to your phone too. [[setup]]")
    reply = await ask(hass, "hey console, connect ring", Context(user_id=hass_admin_user.id))
    await hass.async_block_till_done()
    address = "/config/integrations/dashboard/add?domain=ring"
    assert reply == f"Tap the button to sign in to Ring. I sent it to your phone too.\n\n[Connect Ring]({address})"
    assert len(mine) == 1 and mine[0].data["data"]["url"] == address == mine[0].data["data"]["clickAction"]
    assert theirs == []  # a sign-in link is never sent to somebody else
    assert '"sent_to":["My phone"]' in model.calls[-1]["messages"][-1]["content"]
    assert not hass.config_entries.flow.async_progress() and not hass.config_entries.async_entries("ring")  # nothing was added


def test_a_link_is_added_once_and_never_read_out_by_a_speaker():
    links = {"/config/x": "Connect X"}
    token = PATH.set(PATH_CHAT)
    try:
        assert with_links("Here.", links) == "Here.\n\n[Connect X](/config/x)"
        assert with_links("Here: [Connect X](/config/x)", links) == "Here: [Connect X](/config/x)"
        PATH.set(PATH_VOICE)
        assert with_links("Here.", links) == "Here."
    finally:
        PATH.reset(token)


async def test_a_service_is_found_by_the_name_people_use(hass, console):
    for said, domain in (("Ring", "ring"), ("google drive", "google_drive"), ("Philips Hue", "hue"), ("hue", "hue"), ("sonoss", "sonos"), ("Amazon Fire TV", "androidtv")):
        service, _ = await connect.find(hass, said)
        assert service and service.domain == domain, said
    service, near = await connect.find(hass, "Philips")
    assert service is None and "Philips Hue" in near
    assert "Spotify" in (await connect.find(hass, "spotfy"))[1]
    got = await connect.start(hass, "a thing nobody makes", None)
    assert got["ok"] is False and "a thing nobody makes" in got["why"] and "link" not in got


async def test_connect_says_so_when_the_maker_wants_a_key_first(hass, console):
    got = await connect.start(hass, "Google Drive", None)
    assert got["ok"] is False and got["needs_key"] and "isn't one tap yet" in got["why"]
    assert got["link"] == "https://www.home-assistant.io/integrations/google_drive/" and "backups" in got["what_it_gives"]


async def test_connecting_a_phone_gives_the_steps_and_the_page_with_the_code(hass, console):
    assert (await connect.start(hass, "my iPhone", None))["ok"] is False  # not linked to a site yet: no address to type
    console.data["site"] = "https://house.example"
    got = await connect.start(hass, "my iPhone", None)
    assert got["ok"] and got["link"] == "https://house.example/_console/" and any("https://house.example" in step for step in got["steps"])
    assert (await connect.start(hass, "Apple TV", None))["service"] == "Apple TV"  # a thing of its own, not a phone


async def test_console_knows_it_can_change_itself(hass, console):
    facts = await about.facts(hass)
    assert facts["how_hard_it_thinks"]["now"] == "usual"
    assert any("change itself" in line for line in facts["this_chat_can"]) and any("connecting" in line for line in facts["this_chat_can"])
    assert any("off switches" in line for line in facts["this_chat_cannot"])
