"""Plain commands understood on the box (plain.py): what it takes, what it must leave alone, and that nothing is
called done that didn't happen. No test here has a model answer unless it says so: a call to one fails it."""

from __future__ import annotations

import probatio as vol
import pytest

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import area_registry as ar, entity_registry as er, llm

from custom_components.console import plain, wording
from custom_components.console.const import PATH_CHAT

from .conftest import link

KITCHEN, HALL, LIVING, BED = "light.k", "light.h", "light.l", "light.b"
KITCHEN_BLIND, LIVING_BLIND, GARAGE = "cover.kb", "cover.lb", "cover.g"
FRONT, BACK, SPEAKER, TV, HEAT = "lock.f", "lock.b", "media_player.l", "media_player.tv", "climate.t"
DIMS = {"supported_color_modes": ["color_temp"], "brightness": 128}
THINGS = {
    KITCHEN: ("Kitchen lights", "Kitchen", "on", DIMS), HALL: ("Ceiling", "Hallway", "on", DIMS), LIVING: ("Floor lamp", "Living Room", "on", DIMS),
    BED: ("Bedroom lamp", "Bedroom", "off", {"supported_color_modes": ["brightness"]}),
    KITCHEN_BLIND: ("Kitchen blinds", "Kitchen", "closed", {"device_class": "blind", "supported_features": 15, "current_position": 0}),
    LIVING_BLIND: ("Big window", "Living Room", "open", {"device_class": "shade", "supported_features": 15, "current_position": 100}),
    GARAGE: ("Garage door", None, "closed", {"device_class": "garage"}),
    FRONT: ("Front door", "Hallway", "locked", {}), BACK: ("Back door", "Kitchen", "unlocked", {}),
    SPEAKER: ("Living room speaker", "Living Room", "playing", {"volume_level": 0.5, "supported_features": 16389, "device_class": "speaker"}),
    TV: ("Big TV", "Living Room", "playing", {"volume_level": 0.2, "supported_features": 16773, "device_class": "tv"}), HEAT: ("Thermostat", "Hallway", "heat", {"temperature": 20, "min_temp": 7, "max_temp": 30}),
}  # fmt: skip


class Act(llm.Tool):
    """Sunrise's `act`, for a pretend house: it does it, reads it back, and refuses a lock without a yes."""

    name, description = "act", "Do one thing"
    parameters = vol.Schema({vol.Required("action"): str, vol.Required("entity_ids"): [str], vol.Optional("data"): dict, vol.Optional("confirmed"): bool})

    def __init__(self, done: list) -> None:
        self.done, self.silent, self.breaks = done, set(), False

    async def async_call(self, hass, tool_input, llm_context):
        args = tool_input.tool_args
        rows = []
        for thing in args["entity_ids"]:
            state = hass.states.get(thing)
            if plain.guarded(hass, thing) and not args.get("confirmed"):
                rows.append({"id": thing, "name": state.name, "result": "REFUSED"})
                continue
            if thing in self.silent:
                rows.append({"id": thing, "name": state.name, "result": "UNREACHABLE"})
                continue
            verb = args["action"].split(".")[1]
            now = {"turn_on": "on", "turn_off": "off", "open_cover": "open", "close_cover": "closed", "lock": "locked", "unlock": "unlocked", "media_pause": "paused", "media_play": "playing"}
            level = {"brightness": round(args["data"]["brightness_pct"] * 2.55)} if "brightness_pct" in args.get("data", {}) else {}
            hass.states.async_set(thing, now.get(verb, state.state), dict(state.attributes) | level)
            rows.append({"id": thing, "name": state.name, "result": "CHECKED", "now": now.get(verb, state.state)})
        self.done.append((args["action"], tuple(args["entity_ids"]), args.get("data") or {}))
        if self.breaks:
            raise RuntimeError("after the fact")
        return llm.ToolResult(data={"results": rows, "change_id": f"act-{len(self.done)}"}, error=False)


class Undo(llm.Tool):
    name, description = "undo", "Put back"
    parameters = vol.Schema({vol.Required("change_id"): str})

    def __init__(self, done: list) -> None:
        self.done = done

    async def async_call(self, hass, tool_input, llm_context):
        self.done.append(("undo", tool_input.tool_args["change_id"]))
        return llm.ToolResult(data={"undone": True}, error=False)


@pytest.fixture
def house(hass, console):
    """Four rooms, and Sunrise. What it did is in `house.done`."""

    class Sunrise(llm.API):
        done: list = []

        async def async_get_api_instance(self, llm_context):
            return llm.APIInstance(self, "", llm_context, tools=[self.act, Undo(self.done)])

    areas, entities = ar.async_get(hass), er.async_get(hass)
    for thing, (name, room, state, more) in THINGS.items():
        domain, own = thing.split(".")
        entities.async_get_or_create(domain, "test", own, suggested_object_id=own)
        entities.async_update_entity(thing, area_id=areas.async_get_or_create(room).id if room else None)
        hass.states.async_set(thing, state, {"friendly_name": name} | more)
        async_expose_entity(hass, "conversation", thing, True)
    hass.states.async_remove("light.kitchen")
    api = Sunrise(hass=hass, id="sunrise", name="Sunrise")
    api.done = []
    api.act = Act(api.done)
    llm.async_register_api(hass, api)
    return api


@pytest.fixture
def say(hass, console, house, model, hass_admin_user):
    async def _say(text: str, chat: str = "one"):
        from homeassistant.components import conversation

        context = Context(user_id=hass_admin_user.id)
        console.via[context.id] = PATH_CHAT
        result = await conversation.async_converse(hass, text, chat, context, "en", agent_id="conversation.console")
        return result.response.speech["plain"]["speech"]

    return _say


ON, OFF = "light.turn_on", "light.turn_off"
TAKEN = {
    "turn off the kitchen lights": [(OFF, (KITCHEN,), {})],
    "Kitchen light off.": [(OFF, (KITCHEN,), {})],
    "um can you turn the the kitchen lights off please": [(OFF, (KITCHEN,), {})],
    "turn of the hallway light": [(OFF, (HALL,), {})],
    "kichen lights off": [(OFF, (KITCHEN,), {})],
    "yo kill the lights in the living room": [(OFF, (LIVING,), {})],
    "lights on in the bedroom": [(ON, (BED,), {})],
    "kitchen and hallway lights off": [(OFF, (KITCHEN, HALL), {})],
    "turn off the lights in the kitchen and the hallway": [(OFF, (KITCHEN, HALL), {})],
    "turn the bedroom lamp on and the kitchen lights off": [(ON, (BED,), {}), (OFF, (KITCHEN,), {})],
    "lights out": [(OFF, (BED, HALL, KITCHEN, LIVING), {})],
    "turn off all the lights": [(OFF, (BED, HALL, KITCHEN, LIVING), {})],
    "turn on every light in the house": [(ON, (BED, HALL, KITCHEN, LIVING), {})],
    "bedroom lamp at 10%": [(ON, (BED,), {"brightness_pct": 10})],
    "set the kitchen lights to 30": [(ON, (KITCHEN,), {"brightness_pct": 30})],
    "set the kitchen lights to thirty percent": [(ON, (KITCHEN,), {"brightness_pct": 30})],
    "full brightness in the kitchen": [(ON, (KITCHEN,), {"brightness_pct": 100})],
    "dim the hallway lights": [(ON, (HALL,), {"brightness_pct": 30})],
    "make the kitchen a bit brighter": [(ON, (KITCHEN,), {"brightness_pct": 75})],
    "make the living room lights warm white": [(ON, (LIVING,), {"color_temp_kelvin": 2700})],
    "close all the blinds": [("cover.close_cover", (KITCHEN_BLIND, LIVING_BLIND), {})],
    "open the kitchen blinds": [("cover.open_cover", (KITCHEN_BLIND,), {})],
    "set the living room shades to 50 percent": [("cover.set_cover_position", (LIVING_BLIND,), {"position": 50})],
    "pause the living room speaker": [("media_player.media_pause", (SPEAKER,), {})],
    "stop the music": [("media_player.media_pause", (SPEAKER,), {})],
    "turn off the big TV": [("media_player.turn_off", (TV,), {})],
    "pause the big TV": [("media_player.media_pause", (TV,), {})],
    "turn the living room speaker down": [("media_player.volume_set", (SPEAKER,), {"volume_level": 0.4})],
    "set the living room speaker volume to 20 percent": [("media_player.volume_set", (SPEAKER,), {"volume_level": 0.2})],
    "make it two degrees warmer": [("climate.set_temperature", (HEAT,), {"temperature": 22})],
}
# Each has a word that changes what it means, or names something this house doesn't have.
LEFT = [
    "don't turn off the kitchen lights", "never turn on the bedroom lamp", "turn off the kitchen lights at 10", "turn off the kitchen lights at 10 pm",
    "turn off the kitchen lights in ten minutes", "turn off the kitchen lights if nobody is home", "turn off the kitchen lights when the movie ends",
    "turn off the kitchen lights for an hour", "turn off the kitchen lights every night", "turn on the bedroom lamp until midnight",
    "turn off all the lights except the kitchen", "turn off all the lights but not the kitchen", "why did the kitchen lights turn off", "who turned on the kitchen lights",
    "what if i turn off the kitchen lights", "i turned off the kitchen lights", "remind me to turn off the kitchen lights", "the kitchen lights are off",
    "turn the kitchen lights off and then on again", "turn off the kitten lights", "turn off the bathroom lights", "turn off the lights", "turn it off", "make it 20 percent",
    "turn off everything", "turn off the kitchen", "leave only the kitchen lights on", "every weekday at 7 in the morning open the kitchen blinds",
    "make a routine that turns off the kitchen lights", "kitchen lights", "kitchen lights off?", "make the living room warm", "make the bedroom brighter",
    "delete the kitchen lights", "rename the kitchen lights to cooking lights", "turn off my husband's lights", "open the front door", "turn on the lights and the oven",
    "set the kitchen lights to 300", "undo that", "yes", "", "turn on the living room speaker", "turn off the living room speaker", "stop the timer", "resume the music", "turn off the kitchen lights and tell me a joke",
]  # fmt: skip


@pytest.mark.parametrize(("text", "wanted"), TAKEN.items())
async def test_what_it_does(hass, console, house, say, text, wanted) -> None:
    words = await say(text)
    assert sorted((a, tuple(sorted(things)), data) for a, things, data in house.done) == sorted((a, tuple(sorted(things)), data) for a, things, data in wanted), words
    assert words and "?" not in words


@pytest.mark.parametrize("text", LEFT)
async def test_what_it_leaves_alone(hass, console, house, text) -> None:
    context = llm.LLMContext(platform="console", context=Context(), language="en", assistant="conversation", device_id=None)
    assert await console.plain.answer(text, "one", context, "en") is None
    assert house.done == []


async def test_a_tv_that_cannot_be_reached_is_left_to_an_agent_that_can_find_out(hass, console, house) -> None:
    hass.states.async_set(TV, "unavailable", {"friendly_name": "Big TV", "device_class": "tv"})
    context = llm.LLMContext(platform="console", context=Context(), language="en", assistant="conversation", device_id=None)
    assert await console.plain.answer("turn on the big tv", "one", context, "en") is None


async def test_only_english_and_only_with_sunrise(hass, console, house) -> None:
    context = llm.LLMContext(platform="console", context=Context(), language="de", assistant="conversation", device_id=None)
    assert await console.plain.answer("turn off the kitchen lights", "one", context, "de") is None


async def test_it_says_what_happened_and_costs_nothing(hass, console, house, say) -> None:
    assert await say("kitchen lights off") == "Kitchen lights off."
    assert await say("lights out") == "4 lights off."
    assert await say("bedroom lamp at 10%") == "Bedroom lamp at 10%."


async def test_a_light_that_does_not_answer_is_never_called_done(hass, console, house, say) -> None:
    house.act.silent = {HALL}
    assert await say("kitchen and hallway lights off") == "Kitchen lights off. Ceiling isn't answering. Check that it has power."
    assert await say("turn off the hallway light") == "Ceiling isn't answering. Check that it has power."


async def test_what_was_tried_is_never_tried_again_by_someone_else(hass, console, house, model, say) -> None:
    link(console)  # a model could answer; it must not get the turn once something may have changed
    house.act.breaks = True
    assert await say("kitchen lights off") == "Kitchen lights did not confirm it. Have a look."
    assert model.calls == []


async def test_one_thing_after_another(hass, console, house, say) -> None:
    await say("turn on the bedroom lamp")
    await say("make it 20 percent")
    await say("same in the hallway")
    assert house.done[1:] == [(ON, (BED,), {"brightness_pct": 20}), (ON, (HALL,), {"brightness_pct": 20})]
    await say("turn off the kitchen lights")
    assert await say("actually turn them back on") == wording.PLAIN_BACK  # as they were, not just on
    assert house.done[-1] == ("undo", "act-4")
    await say("close the living room blinds")
    await say("never mind, open them again")
    assert house.done[-1] == ("cover.open_cover", (LIVING_BLIND,), {})


async def test_another_chat_does_not_know_what_it_is(hass, console, house, model, say) -> None:
    link(console)
    await say("turn on the bedroom lamp")
    model.say("Which one? [[control]]")
    assert "Which" in await say("make it 20 percent", chat="two")
    model.say("The moon is far. [[other]]")
    await say("how far is the moon")  # somebody else answered in between
    model.say("Which one? [[control]]")
    assert "Which" in await say("make it 20 percent")


async def test_a_garage_door_and_a_lock_wait_for_a_yes(hass, console, house, say) -> None:
    for text, ask, action, thing in (
        ("open the garage door", "Open the garage door?", "cover.open_cover", GARAGE), ("open the garage", "Open the garage door?", "cover.open_cover", GARAGE),
        ("unlock the front door", "Unlock the front door?", "lock.unlock", FRONT), ("lock the back door", "Lock the back door?", "lock.lock", BACK),
    ):  # fmt: skip
        house.done.clear()
        assert await say(text) == ask
        assert house.done == []
        await say(wording.plain_yes(ask.split()[0].lower()))
        assert house.done == [(action, (thing,), {})]


@pytest.mark.parametrize("no", [wording.PLAIN_NO, "no", "nope", "don't", "never mind"])
async def test_no_leaves_the_door(hass, console, house, say, no) -> None:
    await say("open the garage door")
    assert await say(no) == wording.PLAIN_LEFT
    assert house.done == []


async def test_a_yes_is_only_for_the_very_next_message(hass, console, house, model, say) -> None:
    link(console)
    await say("open the garage door")
    await say("kitchen lights off")
    house.done.clear()
    model.say("Yes to what? [[other]]")
    await say("yes")
    assert house.done == []
    await say("open the garage door")
    model.say("Yes to what? [[other]]")
    await say("yes", chat="two")  # and only in the chat it was asked in
    assert house.done == []


async def test_a_door_among_other_things_goes_to_the_agent_that_asks(hass, console, house, model, say) -> None:
    link(console)
    model.say("Shall I open the garage door too? [[control]]")
    assert "Shall I" in await say("turn off the kitchen lights and open the garage door")
    assert house.done == []


async def test_home_assistants_own_agent_never_moves_a_door(hass, console, model) -> None:
    """Without Sunrise there is nobody here to ask, so it goes on to an agent that does."""
    from pytest_homeassistant_custom_component.common import async_mock_service

    from homeassistant.components import conversation

    hass.states.async_set(GARAGE, "closed", {"friendly_name": "Garage door", "device_class": "garage"})
    async_expose_entity(hass, "conversation", GARAGE, True)
    moved = async_mock_service(hass, "cover", "open_cover")
    link(console)
    model.say("Open it? [[control]]")
    result = await conversation.async_converse(hass, "open the garage door", None, Context(), "en", agent_id="conversation.console")
    assert result.response.speech["plain"]["speech"] == "Open it?"
    assert moved == []


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("is the kitchen light on?", "Yes, it's on."), ("is the bedroom lamp on", "No, it's off."), ("is the garage door closed?", "Yes, it's closed."),
        ("are all the doors locked?", "No. Back door is unlocked."), ("are any blinds open?", "Yes: Big window."), ("is the front door locked?", "Yes, it's locked."),
        ("are the kitchen and hallway lights on?", "Yes: Kitchen lights and Ceiling."),
    ],
)  # fmt: skip
async def test_questions_are_answered_from_the_things_themselves(hass, console, house, say, text, answer) -> None:
    assert await say(text) == answer
    assert house.done == []


async def test_what_a_question_was_about_can_be_switched_next(hass, console, house, say) -> None:
    await say("is the kitchen light on?")
    await say("turn it off")
    assert house.done == [(OFF, (KITCHEN,), {})]
    assert await say("are all the doors locked?")
    assert console.plain._recent.get("one") is None  # a door is never "it"


async def test_a_question_about_nothing_it_knows_is_not_a_yes(hass, console, model) -> None:
    """Home Assistant says "Yes" to "are all the doors locked?" in a house where no lock is shared with it."""
    from homeassistant.components import conversation

    link(console)
    model.say("I can't see any locks. [[status]]")
    result = await conversation.async_converse(hass, "are all the doors locked?", None, Context(), "en", agent_id="conversation.console")
    assert "can't see" in result.response.speech["plain"]["speech"]


# Somebody moved bedrooms, the two rooms swapped names, and the lights kept their old ids. On a real house the quick
# model then went by the ids, and three of five "off"s reached the wrong bedroom (2026-12-23).
MINE, SPARE = "light.guest_bedroom_main_lights", "light.asha_bedroom_main_lights"


@pytest.fixture
def swapped(hass, house):
    areas, entities = ar.async_get(hass), er.async_get(hass)
    for thing, name, room in ((MINE, "Asha Bedroom Main Lights", "Asha Bedroom"), (SPARE, "Guest Bedroom Main Lights", "Guest Bedroom")):
        entities.async_get_or_create("light", "test", thing, suggested_object_id=thing.split(".")[1])
        entities.async_update_entity(thing, area_id=areas.async_get_or_create(room).id)
        hass.states.async_set(thing, "on", {"friendly_name": name} | DIMS)
        async_expose_entity(hass, "conversation", thing, True)
    return house


THEIRS = {
    "turn off the lights in Asha's room": (OFF, {}),
    "turn off Asha's lights": (OFF, {}),
    "ashas lihgts off": (OFF, {}),
    "um can you like turn the the asha bedroom light off": (OFF, {}),
    "Asha’s bedroom lights off": (OFF, {}),
    "lights on in Asha's room": (ON, {}),
    "set Asha's lights to 30 percent": (ON, {"brightness_pct": 30}),
    "Asha's room lights at 10%": (ON, {"brightness_pct": 10}),
}


@pytest.mark.parametrize("text", THEIRS)
async def test_somebodys_room_is_theirs_whatever_the_ids_say(say, swapped, text) -> None:
    await say(text)
    action, data = THEIRS[text]
    assert swapped.done == [(action, (MINE,), data)]


async def test_a_question_about_somebodys_room_is_about_theirs(hass, say, swapped) -> None:
    hass.states.async_set(MINE, "off", {"friendly_name": "Asha Bedroom Main Lights"} | DIMS)
    for text in ("are the lights on in Asha's room?", "is Asha's light on?"):
        assert "off" in (said := await say(text)) and "Guest" not in said


async def test_a_name_on_two_rooms_is_not_guessed(hass, console, say, swapped, model) -> None:
    """Asha has an office too: her lights could be either's, so that isn't for a pattern to decide."""
    ar.async_get(hass).async_get_or_create("Asha Office")
    link(console)
    model.say("Which room?")
    assert await say("turn off Asha's lights") == "Which room?" and swapped.done == []


async def test_the_model_is_told_when_an_id_names_another_room(hass, swapped) -> None:
    from custom_components.console.conversation import devices_block

    told = devices_block(hass).splitlines()
    assert f"Asha Bedroom | Asha Bedroom Main Lights | on | {MINE} (an old id: this is not in Guest Bedroom)" in told
    assert f"Guest Bedroom | Guest Bedroom Main Lights | on | {SPARE} (an old id: this is not in Asha Bedroom)" in told
    assert sum("an old id" in line for line in told) == 2  # and nothing else in the house is called into question
