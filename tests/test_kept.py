"""House rules on Console's own ways of switching things (kept.py). Sunrise keeps the rules; every way Console
switches something without Sunrise's tools has to ask them first."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import area_registry as ar, entity_registry as er, llm
from homeassistant.setup import async_setup_component

from custom_components.console import kept, music, toolbox

from .conftest import ask, link
from .test_music import speakers  # noqa: F401 (a fixture)

WORDS = "Only I touch the kitchen light"


class Rules:
    """Sunrise's rules, as far as Console reads them: rows, and held()."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(self, words: str, *things: str, anyone_may: tuple[str, ...] = ()) -> None:
        self.rows.append({"words": words, "things": things, "anyone_may": anyone_may})

    def held(self, entity_id: str, action: str | None = None) -> dict | None:
        return next((r for r in self.rows if entity_id in r["things"] and action not in r["anyone_may"]), None)


@pytest.fixture
def rules(hass) -> Rules:
    entry = MockConfigEntry(domain="sunrise", title="Sunrise")
    entry.add_to_hass(hass)
    entry.runtime_data = SimpleNamespace(store=None, rules=Rules())
    return entry.runtime_data.rules


@pytest.fixture
async def robin(hass) -> Context:
    """Someone signed in who isn't an administrator. (Home Assistant makes the first person the owner.)"""
    await hass.auth.async_create_user("Alex Doe", group_ids=["system-admin"])
    return Context(user_id=(await hass.auth.async_create_user("Robin Doe", group_ids=["system-users"])).id)


async def test_a_plain_command_done_at_home_is_held_for_everyone_but_administrators(hass, console, model, lights_off, rules, robin, hass_admin_user):
    rules.add(WORDS, "light.kitchen")
    for who in (robin, Context()):  # Context(): a voice speaker, nobody signed in
        assert WORDS in await ask(hass, "turn off the kitchen light", who)
    assert lights_off == [] and model.calls == []  # not switched, and not handed on to be tried another way
    await ask(hass, "turn off the kitchen light", Context(user_id=hass_admin_user.id))
    assert len(lights_off) == 1


async def test_a_house_without_rules_or_with_an_older_sunrise_is_as_before(hass, console, lights_off, robin):
    await ask(hass, "turn off the kitchen light", robin)
    entry = MockConfigEntry(domain="sunrise", title="Sunrise")
    entry.add_to_hass(hass)
    entry.runtime_data = SimpleNamespace(store=None)  # from before house rules
    await ask(hass, "turn off the kitchen light", robin)
    assert len(lights_off) == 2


async def test_asking_what_is_on_is_never_held(hass, console, rules, robin):
    rules.add(WORDS, "light.kitchen")
    assert WORDS not in await ask(hass, "is the kitchen light on", robin)


async def test_a_command_that_is_only_partly_kept_goes_to_the_agent_that_can_do_the_rest(hass, console, model, lights_off, rules, robin):
    link(console)
    hass.states.async_set("light.hall", "on", {"friendly_name": "Hall light"})
    async_expose_entity(hass, "conversation", "light.hall", True)
    rules.add(WORDS, "light.kitchen")
    model.say("I turned the hall light off. The kitchen one isn't mine to touch.")
    assert "hall light" in await ask(hass, "turn off all the lights", robin)
    assert lights_off == [] and len(model.calls) == 1  # Home Assistant's agent would have switched both


async def test_with_the_cloud_agent_away_a_partly_kept_command_is_refused_not_run(hass, console, lights_off, rules, robin):
    hass.states.async_set("light.hall", "on", {"friendly_name": "Hall light"})
    async_expose_entity(hass, "conversation", "light.hall", True)
    rules.add(WORDS, "light.kitchen")
    assert WORDS in await ask(hass, "turn off all the lights", robin)
    assert lights_off == []


async def test_what_anyone_may_do_still_works_at_home(hass, console, rules, robin):
    hass.states.async_set("switch.heater", "on", {"friendly_name": "Bathroom heater"})
    async_expose_entity(hass, "conversation", "switch.heater", True)
    on, off = async_mock_service(hass, "homeassistant", "turn_on"), async_mock_service(hass, "homeassistant", "turn_off")
    rules.add("Only I turn the heater on", "switch.heater", anyone_may=("switch.turn_off",))
    assert "Only I turn" not in await ask(hass, "turn off the bathroom heater", robin)
    assert "Only I turn" in await ask(hass, "turn on the bathroom heater", robin)
    assert len(off) == 1 and on == []


async def test_a_sentence_that_names_a_room_and_not_the_thing_is_held(hass, console, rules, robin):
    """"Vacuum the den": the vacuum isn't in the den, and isn't named."""
    den = ar.async_get(hass).async_create("Den")
    dock = er.async_get(hass).async_get_or_create("vacuum", "demo", "v", suggested_object_id="dusty")
    hass.states.async_set(dock.entity_id, "docked", {"friendly_name": "Dusty"})
    async_expose_entity(hass, "conversation", dock.entity_id, True)
    rules.add("The vacuum is mine", dock.entity_id)
    held = await kept.holds(hass, robin.user_id)
    said = SimpleNamespace(intent=SimpleNamespace(name="HassVacuumCleanArea"), entities={"area": SimpleNamespace(value=den.name)})
    why, everything = kept.of_sentence(hass, said, held)
    assert "The vacuum is mine" in why and everything


async def test_a_learned_sentence_is_held(hass, console, lights_off, rules, robin, hass_admin_user):
    console.data["learned"].append({"id": "a1", "sentence": "movie time", "action": "light.turn_off", "entity_ids": ["light.kitchen"], "data": {}, "uses": 0})
    console.learned.start()
    rules.add(WORDS, "light.kitchen")
    assert WORDS in await ask(hass, "movie time", robin)
    assert lights_off == [] and console.data["learned"][0]["uses"] == 0
    await ask(hass, "movie time", Context(user_id=hass_admin_user.id))
    assert len(lights_off) == 1


async def test_a_kept_speaker_is_not_played_moved_or_turned_up(hass, console, speakers, rules, robin):  # noqa: F811
    _, asked = speakers
    volume = async_mock_service(hass, "media_player", "volume_set")
    rules.add("The kitchen speaker is mine", "media_player.kitchen_kitchen")  # the twin another integration shows
    held = await kept.holds(hass, robin.user_id)
    for args in ({"op": "play", "room": "Kitchen", "what": "redrum"}, {"op": "control", "room": "Kitchen", "action": "volume", "volume": 90},
                 {"op": "move", "room": "Living Room", "to": "Kitchen"}, {"op": "move", "room": "Kitchen", "to": "Living Room"}):
        with pytest.raises(music.Refused, match="The kitchen speaker is mine"):
            await music.run(hass, args, held)
    assert volume == [] and asked == []
    await music.run(hass, {"op": "play", "room": "Living Room", "what": "redrum"}, held)
    assert [c.data["entity_id"] for c in asked] == [["media_player.living_room"]]


async def test_the_music_tool_asks_the_rules_for_whoever_is_talking(hass, console, speakers, rules, robin, hass_admin_user):  # noqa: F811
    rules.add("The kitchen speaker is mine", "media_player.kitchen")
    link(console)
    for who, stopped in ((robin.user_id, True), (None, True), (hass_admin_user.id, False)):
        ctx = llm.LLMContext(platform="console", context=Context(user_id=who), language="en", assistant="conversation", device_id=None)
        api = await llm.async_get_api(hass, "console", ctx)
        result = await api.async_call_tool(llm.ToolInput(tool_name="music", tool_args={"op": "play", "room": "Kitchen", "what": "redrum"}))
        assert ("The kitchen speaker is mine" in str(result.data)) is stopped, who


async def test_a_suggestion_for_a_kept_thing_is_not_offered_and_a_tap_does_nothing(hass, console, lights_off, rules, robin, hass_admin_user):
    hass.states.async_set("light.hall", "on", {"friendly_name": "Hall light"})
    async_expose_entity(hass, "conversation", "light.hall", True)
    everyone = {c["id"] for c in (await console.suggestions.listing())["suggested"]}
    rules.add("The lights are mine", "light.kitchen", "light.hall")
    theirs = {c["id"] for c in (await console.suggestions.listing(admin=False, user_id=robin.user_id))["suggested"]}
    assert "off:lights" in everyone and "off:lights" not in theirs
    with pytest.raises(Exception, match=r".+"):
        await console.suggestions.tap("off:lights", robin.user_id)
    assert lights_off == []


def test_talk_of_who_may_do_what_brings_the_rules_tool_out():
    for said in ("only I should change the heating", "nobody but me unlocks the front door", "the kids can't use the TV after nine", "what are the house rules"):
        assert toolbox.offered("house_rules", toolbox.for_text(said)), said
    assert not toolbox.offered("house_rules", toolbox.for_text("turn off the kitchen light"))


SUNRISE = Path(os.environ.get("SUNRISE_REPO") or Path(__file__).resolve().parents[2] / "sunrise") / "custom_components"


@pytest.mark.skipif(not (SUNRISE / "sunrise" / "rules.py").is_file(), reason="that Sunrise is from before house rules")
async def test_with_the_real_sunrise(hass, console, lights_off, robin, hass_admin_user, monkeypatch):
    """Not a stand-in: Sunrise itself set up beside Console, a rule made with its tool, and a member stopped at home."""
    import custom_components

    monkeypatch.setattr(custom_components, "__path__", [*custom_components.__path__, str(SUNRISE)])
    hass.data.pop("custom_components", None)
    assert await async_setup_component(hass, "onboarding", {})
    entry = MockConfigEntry(domain="sunrise", title="Sunrise")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    ctx = llm.LLMContext(platform="console", context=Context(user_id=hass_admin_user.id), language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sunrise", ctx)
    made = await api.async_call_tool(llm.ToolInput(tool_name="house_rules", tool_args={"op": "add", "words": WORDS, "things": ["light.kitchen"]}))
    assert not made.error, made.data
    assert WORDS in await ask(hass, "turn off the kitchen light", robin)
    assert lights_off == []
    await ask(hass, "turn off the kitchen light", Context(user_id=hass_admin_user.id))
    assert len(lights_off) == 1

    # Console's own understanding of a plain command (plain.py) goes through Sunrise's `act`: the rest is done, and said.
    hass.states.async_set("light.hall", "on", {"friendly_name": "Hall light"})
    hass.states.async_set("lock.front", "locked", {"friendly_name": "Front door"})
    for thing in ("light.hall", "lock.front"):
        async_expose_entity(hass, "conversation", thing, True)
    made = await api.async_call_tool(llm.ToolInput(tool_name="house_rules", tool_args={"op": "add", "words": "Nobody else unlocks the front door", "things": ["lock.front"]}))
    assert not made.error, made.data
    reply = await ask(hass, "turn off the kitchen light and the hall light", robin)
    assert WORDS in reply and [call.data["entity_id"] for call in lights_off[1:]] == [["light.hall"]], reply
    unlocked = async_mock_service(hass, "lock", "unlock")
    assert "Nobody else unlocks" in await ask(hass, "unlock the front door", robin)  # at once, not after asking "shall I?"
    await ask(hass, "yes, unlock it", robin)
    assert unlocked == []
