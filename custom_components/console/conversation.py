"""Console's agent: the conversation agent behind Assist and the chat card.

One turn: Home Assistant's own agent first (no model, no internet). If it has no answer, the cloud
agent, on the household's own short-lived inference key, with Sunrise's tools and Console's. If the
cloud agent can't be used (a switch is off, the allowance is spent, the relay is out of reach, the model
fails) the person is told so plainly and the house keeps working on the local agent.

While a turn runs, the chat card is told what is happening as it happens (trail.py): where the request
went and why, the model's thinking, each tool it used and what came back, a hand-up to the stronger
model. A chat turn's steps are kept with its reply in that person's chat history on the box; a turn
leaves one route and one label, and nothing that was said, in this month's counts.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
import json
import logging
import math
import time
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, intent, llm
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.json import json_dumps
from homeassistant.util import slugify

from . import adapters, app, browse, connect, features, kept, metrics, openrouter, preferences, router, search, sharing, timings, toolbox, tools, topics, wording
from . import screens  # a screen under the reply (owner, 2026-12-30)
from .const import (
    AGENT_NAME,
    BROWSE_WHOLE_S,
    DOMAIN,
    EFFORT_FAST,
    EFFORT_FULL,
    EFFORT_HIGH,
    EFFORT_MEDIUM,
    LLM_API_ASSIST,
    LLM_API_SUNRISE,
    MAX_TOOL_ROUNDS,
    MAX_TOOL_ROUNDS_FULL,
    MODEL_NAMES,
    MODEL_TIMEOUT_HIGH_S,
    MODEL_TIMEOUT_S,
    MUST_THINK,
    PATH_ASSIST,
    PATH_AUTOMATIONS,
    PATH_CHAT,
    PATH_SUGGESTIONS,
    PATH_VOICE,
    ROUTE_FALLBACK,
    ROUTE_FAST,
    ROUTE_FULL,
    ROUTE_LOCAL,
    ROUTE_PRO,
    SAME_AGAIN,
    TOOL_S,
    TURN_S,
    TURN_S_UNATTENDED,
    TURN_USD,
    WRAP_UP_S,
)
from .extras import Extra
from . import harness  # the loop in the cloud, for a house set to it
from .plain import guarded
from .state import ASKER, CHAT, PATH, STARTED, ConsoleData
from .stop import GRACE_S, Stop, Stopped
from .trail import LabelGate, Trail, tool_step

_LOGGER = logging.getLogger(__name__)
USING = ("browse", "phone")  # tools that hand the job to an agent of its own, and end the request with what it says
WEBSITE = "website"  # marks a reply in the chat log that a website had a hand in (browse.quoted)
TRAIL: ContextVar[Trail | None] = ContextVar("console_trail", default=None)  # the running request's, for what is said without one

PROMPT = """You are Console, this home's assistant, answering inside Home Assistant. Be brief and plain:
one or two short sentences unless the person asks for more. Do the thing with your tools, then say what
actually happened. Never say something worked unless a tool result shows it. Simple Markdown is fine; never
show tool names or entity ids unless asked. Never say you can't play or find music before trying the music tool.
When the person wants to be shown around, get started or set the house up, call get_skill for
the skill named welcome and follow it exactly: a skill's stages, questions and wording replace the brevity rule, one question at a time.
You can change yourself when they ask (the settings tool) and connect or add a service, an account, a brand of device or
their phone (the connect tool, straight away: it downloads what it needs, and its button appears under your reply by itself).
The person is not technical and never needs to be. Do each step yourself whenever a tool can, and never tell anyone to
look something up, open a settings page, find an address or copy a key. You keep the house's keys and passwords (the vault
tool) and use them where they're needed; you never see one and never say one. For anything the house itself can't
answer, search the web first (the search tool): it is the first step of any research. To get something done on a website
(book, order, fill in a form, something in an account) use the browse tool. If one request needs both, search, answer,
and offer to do the rest. A maker's app (the phone tool, in a house that has a phone) is for smart-home things that
the house's own tools can't do.
When they need something your tools can't do (the router's own pages, a shell on the box, installing programs on the
box, files outside Home Assistant), call console_cannot instead of improvising. When you can't go on without something only the person can say (which one, how much, yes or no to
something risky), call console_ask with the question: never guess, and never ask what you can find out with a tool.
End your final reply with one label in double square brackets for the kind of request:
[[control]] (switching or setting a device), [[status]] (a question about the house), [[customization]]
(dashboards, routines, names, memory), [[setup]] (adding devices, first-time setup),
[[troubleshooting]] (something is broken) or [[other]]."""

WRAP_UP = (
    "(From Console, not the person: this has gone on long enough, so there are no tools any more. Answer now, in one to "
    "three short sentences: what is done, going only by the tool results above, and what isn't. Offer to go on with the rest.)"
)

DEVICES_HEADER = (
    "\n\nThings you may switch right now (room | name | state | entity id). Find what the person means by its room "
    "and name, never by the words in its id: a room gets renamed and its things keep their old ids. Use these ids with "
    "the act tool directly; call house_map only when what the person means isn't here. For a question about what is on, "
    "off, playing or unreachable right now, answer from this list without calling a tool.\n"
)
ACTIONABLE = (
    "light", "switch", "fan", "media_player", "climate", "cover", "scene", "script", "vacuum", "humidifier",
    "input_boolean", "lock",
)  # fmt: skip

# Console says it's on it when there are no words of an answer this long after somebody asked: soon when the request needs
# thinking about, which takes seconds; otherwise only once the answer is later than it should be (PRINCIPLES.md: two seconds).
FIRST_S, FIRST_LATE_S = 0.7, 2.0
STILL_GOING = 3  # model calls after which a request that looked simple gets a little thinking
ESCALATE = "console_escalate"
ESCALATE_TOOL = {
    "type": "function",
    "function": {
        "name": ESCALATE,
        "description": (
            "Hand this request to a stronger, slower model. Use it only when the request needs careful "
            "multi-step work you aren't confident you can get right. Never for a simple command or question."
        ),
        "parameters": {"type": "object", "properties": {"reason": {"type": "string"}}},
    },
}
CANNOT = "console_cannot"
CANNOT_TOOL = {
    "type": "function",
    "function": {
        "name": CANNOT,
        "description": (
            "Say plainly that your tools can't do what was asked: anything needing the router's own pages, a shell on the "
            "box, installing programs or files outside Home Assistant, or a website when you have no browse tool. Try your own tools "
            "first. Give the nearest thing the person can do instead. Never put a password, key or token in any field."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "why": {"type": "string", "description": "why you can't, in a few plain words the person would use"},
                "found": {"type": "string", "description": "what you checked and found that helps them, in one sentence"},
                "steps": {"type": "array", "items": {"type": "string"}, "description": "how they can do it themselves: up to five short, plain steps anyone could follow, with nothing to look up, find or copy. Leave out when you aren't sure"},
            },
            "required": ["why"],
        },
    },
}

ASK = "console_ask"
ASK_TOOL = {
    "type": "function",
    "function": {
        "name": ASK,
        "description": (
            "Ask the person the one thing you need before you can do what they asked. Your turn ends with the question, and "
            "they answer in their next message. Not for offering more help, and not when a tool could tell you."
        ),
        "parameters": {
            "type": "object",
            "properties": {"question": {"type": "string", "description": "one short question, in the language they used"}},
            "required": ["question"],
        },
    },
}
# Console's own addition to Sunrise's `act`, taken off again before the call is made. True lets the reply come from the
# read-back; anything else means another model call, so "lights off, and what's the weather?" keeps its second half.
FINISHES = "finishes"
FINISHES_FIELD = {
    "type": "boolean",
    "description": (
        "true only when this one call is everything the person asked for: nothing else to do, look up, answer or explain "
        "afterwards. false when anything is left."
    ),
}


class Escalate(Exception):
    """Flash handed the turn up to Pro."""


class GaveUp(openrouter.ModelError):
    """This request ends here: no other model takes it over."""


class Cannot(Exception):
    """The model said its tools can't do this: the reply is that, in Console's words."""

    def __init__(self, reply: str) -> None:
        super().__init__("can't be done from here")
        self.reply = reply


@dataclass
class Turn:
    route: str
    text: str = ""
    cost_usd: float = 0.0
    calls: list[tuple[str, dict]] = field(default_factory=list)
    label: str | None = None
    model_calls: int = 0
    groups: set[str] = field(default_factory=set)  # the kinds of tool it has (toolbox.py)
    eased: bool = False  # thinking was turned off because the request looked simple, not because the household wants less
    system: str = ""  # the whole instructions, before what this request doesn't need is left out
    began: int = 0  # where in the chat log it started
    until: float = math.inf  # on the monotonic clock: when somebody has waited long enough
    seen: Counter = field(default_factory=Counter)  # each call with its answer, to notice one going in circles
    links: dict[str, str] = field(default_factory=dict)  # what a tool gave to tap (address: words), shown under the reply
    website: bool = False  # a website had a hand in the reply
    outside: bool = False  # it has read what a web search found: from here on it can only search again and answer (search.py)
    view: str | None = None  # the web browser to show under the reply (browse.py)
    screen: dict[str, Any] | None = None  # the screen to show under the reply (screens.py): Console's own, never a model's
    choices: list[str] = field(default_factory=list)  # what can be said back with a tap: Console's own, never a model's
    stop: Stop = field(default_factory=Stop)
    cloud: harness.Cloud | None = None  # its link to the loop in the cloud, in a house set to it (harness.py)
    words: str = ""  # what it has written of its reply so far
    model: str = ""  # the name of the model at work, when the person picked one: shown under the reply


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([ConsoleAgent(hass, entry)])


def _tool_schema(tool: llm.Tool, serializer) -> dict[str, Any]:
    import probatio  # noqa: PLC0415 (Home Assistant's own schema library)

    schema = probatio.to_openapi(tool.parameters, custom_serializer=serializer, openapi_version="3.1.0")
    schema = {k: v for k, v in schema.items() if k not in ("oneOf", "anyOf", "allOf")}
    spec: dict[str, Any] = {"name": tool.name, "parameters": schema}
    if tool.description:
        spec["description"] = tool.description
    if _bare(tool.name) == "act":
        spec["parameters"] = schema | {"properties": (schema.get("properties") or {}) | {FINISHES: FINISHES_FIELD}}
    return {"type": "function", "function": spec}


def _to_message(content: conversation.Content) -> dict[str, Any] | None:
    """One chat-log entry as the provider's message."""
    if isinstance(content, conversation.ToolResultContent):
        return {
            "role": "tool",
            "tool_call_id": content.tool_call_id,
            "content": json_dumps({"data": content.result.data, "error": content.result.error}),
        }
    if content.role in ("system", "user"):
        return {"role": content.role, "content": content.content} if content.content else None
    if content.role == "assistant":
        website = getattr(content, "native", None) == WEBSITE
        message: dict[str, Any] = {"role": "assistant", "content": browse.quoted(content.content) if website else content.content}
        if isinstance(content, conversation.AssistantContent) and content.tool_calls:
            message["tool_calls"] = [
                {
                    "type": "function",
                    "id": call.id,
                    "function": {"name": call.tool_name, "arguments": json_dumps(call.tool_args)},
                }
                for call in content.tool_calls
            ]
        return message
    return None


def _messages(contents: list[conversation.Content]) -> list[dict[str, Any]]:
    """The chat log as the provider wants it. What a tool said after its request was stopped came too late to count,
    and a result with no call before it would be refused."""
    out, waiting = [], set()
    for content in contents:
        if isinstance(content, conversation.ToolResultContent):
            if content.tool_call_id not in waiting:
                continue
            waiting.discard(content.tool_call_id)
        else:
            waiting = {call.id for call in getattr(content, "tool_calls", None) or []}
        if message := _to_message(content):
            out.append(message)
    return out


def done_so_far(contents: list[conversation.Content]) -> tuple[list[str], list[str], bool]:
    """What had already happened when a request was stopped, by what each tool gave back: the things that switched,
    the kinds of thing that changed, and whether something may still be going."""
    calls = {call.id: call for content in contents for call in getattr(content, "tool_calls", None) or []}
    switched: dict[str, str] = {}
    changed: list[str] = []
    still = False
    for content in contents:
        if not isinstance(content, conversation.ToolResultContent):
            continue
        name, data = _bare(content.tool_name), content.result.data
        data = data if isinstance(data, dict) else {}
        if "stopped" in data:
            still = True
        elif content.result.error or data.get("ok") is False:
            continue
        elif name == "act":
            for row in data.get("results") or []:
                if row.get("result") == "CHECKED":
                    switched[str(row.get("id"))] = f"{row.get('name') or row.get('id')} is {row.get('now')}"
                elif row.get("result") == "NOT CONFIRMED":
                    still = True
        elif name in wording.STOPPED_CHANGED:
            call = calls.get(content.tool_call_id)
            reads = str((call.tool_args if call else {}).get("op") or "") in ("list", "get", "check", "search", "library", "speakers", "queue", "read")
            if not reads and (what := wording.STOPPED_CHANGED[name]) not in changed:
                changed.append(what)
    return list(switched.values()), changed, still


def devices_block(hass: HomeAssistant) -> str:
    """The things the owner exposed to Assist, so a plain command needs no lookup first. Speakers are
    left out when Music Assistant runs them: the music tool knows them by room, once each."""
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose  # noqa: PLC0415

    entities, devices, areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
    music = bool(tools.music_players(hass))
    lines = []
    for state in hass.states.async_all(ACTIONABLE):
        if not async_should_expose(hass, conversation.DOMAIN, state.entity_id):
            continue
        if music and state.domain == "media_player":
            continue
        # An app's own record (adapters.py): what it calls noise isn't listed, and a device's main controls come first.
        if (role := adapters.role(hass, state.entity_id)) == "hide":
            continue
        entry = entities.async_get(state.entity_id)
        area_id = entry.area_id if entry else None
        if entry and not area_id and entry.device_id and (device := devices.async_get(entry.device_id)):
            area_id = device.area_id
        area = areas.async_get_area(area_id).name if area_id and areas.async_get_area(area_id) else "-"
        # Vishal moved rooms, the lights' ids stayed, and three of five "off"s went to the wrong bedroom (2026-12-23).
        words = f"_{state.object_id}_"
        old = max((room.name for room in areas.async_list_areas() if room.name != area and f"_{slugify(room.name)}_" in words), key=len, default=None)
        stale = f" (an old id: this is not in {old})" if old and area != "-" and f"_{slugify(area)}_" not in words else ""
        lines.append((role == "more", f"{area} | {state.name} | {state.state} | {state.entity_id}{stale}"))
    block = DEVICES_HEADER + "\n".join(line for _, line in sorted(lines)[:250]) if lines else ""
    if music:
        players = ", ".join(f"{p['name']} ({p['state']})" for p in tools.music_players(hass))
        block += f"\nSpeakers, through the music tool only: {players}."
    return block + app.hint(hass)  # the devices whose app can do more than switch them


def _bare(tool_name: str) -> str:
    """A tool's own name, without the prefix Home Assistant adds when several APIs are merged."""
    return tool_name.rsplit("__", 1)[-1]


def moves_guarded(hass: HomeAssistant, result) -> bool:
    """Whether a sentence Home Assistant recognised would move a lock, an alarm, a garage door or a gate."""
    if any(part in result.intent.name for part in ("GetState", "GetCurrent", "GetWeather")):
        return False
    said = {name: found.value for name, found in (getattr(result, "entities", None) or {}).items() if isinstance(getattr(found, "value", None), str)}
    wanted = intent.MatchTargetsConstraints(
        name=said.get("name"), area_name=said.get("area"), floor_name=said.get("floor"),
        domains={said["domain"]} if "domain" in said else None, device_classes={said["device_class"]} if "device_class" in said else None,
        assistant=conversation.DOMAIN, allow_duplicate_names=True,
    )  # fmt: skip
    return wanted.has_constraints and any(guarded(hass, state.entity_id) for state in intent.async_match_targets(hass, wanted).states)


def about(response: intent.IntentResponse) -> list[str]:
    """The things an answer of Home Assistant's own agent was about."""
    changed = [target.id for target in response.success_results if target.id and target.type is intent.IntentResponseTargetType.ENTITY]
    return changed or [state.entity_id for state in response.matched_states]


def confirmed_reply(calls: list[llm.ToolInput], results: list[conversation.ToolResultContent]) -> str | None:
    """A plain command that every device confirmed gets its reply from the read-back, with no second
    model call. None when anything wasn't a confirmed `act`."""
    if not calls or len(results) != len(calls) or any(_bare(call.tool_name) != "act" for call in calls):
        return None
    rows = []
    for result in results:
        data = result.result.data
        if result.result.error or not isinstance(data, dict) or not data.get("results"):
            return None
        rows += data["results"]
    if any(row.get("result") != "CHECKED" for row in rows):
        return None
    if len(rows) == 1:
        row = rows[0]
        now = f" is {row['now']}" if row.get("now") else ""
        level = f" at {row['brightness_pct']}%" if row.get("brightness_pct") is not None and row.get("now") == "on" else ""
        return f"Done. {row.get('name') or row.get('id')}{now}{level}."
    names = ", ".join(str(row.get("name") or row.get("id")) for row in rows[:6])
    return f"Done. {len(rows)} things changed: {names}{' and more' if len(rows) > 6 else ''}."


def went_wrong(calls: list[llm.ToolInput], results: list[conversation.ToolResultContent]) -> bool:
    """Whether something that was to change in the house didn't. Looking something up and not finding it isn't that."""
    acts = [r for r in results if _bare(r.tool_name) == "act" or _bare(r.tool_name).startswith("Hass")]
    for result in acts:
        data = result.result.data if isinstance(result.result.data, dict) else {}
        if result.result.error or data.get("error") or any(row.get("result", "CHECKED") != "CHECKED" for row in data.get("results") or [] if isinstance(row, dict)):
            return True
    return False


def ask_first(result: conversation.ToolResultContent) -> tuple[str, list[str]] | None:
    """What to ask the person, and what they can tap to answer: when connecting something takes an add-on they haven't
    said yes to, or when nobody knows yet whose it is."""
    data = result.result.data
    # The vault asks before it forgets something (vault.py). "app" (app.py): an app's own ability on something that
    # asks first. The yes is the person's there too.
    if _bare(result.tool_name) not in ("connect", "vault", "app") or not isinstance(data, dict) or data.get("status") not in ("ask_first", "ask_which"):
        return None
    return data["ask"], data.get("choices") or [wording.EXTRA_YES, wording.EXTRA_NO]


def put_away(content: list[Any]) -> None:
    """Take what a web search found out of the chat's memory, once the request that read it is over. The reply holds what
    mattered, kept as a website's words; a later request has all the house's tools, and must not read a page raw."""
    for at, one in enumerate(content):
        if isinstance(one, conversation.ToolResultContent) and _bare(one.tool_name) == "search" and isinstance(one.result.data, dict) and "quote" in one.result.data:
            content[at] = replace(one, result=llm.ToolResult(data={"ok": True, "read": "what was found is in the reply the person got"}, error=False))


def in_english(text: str) -> bool:
    """Near enough: Console's own "Done" is English, so somebody writing another alphabet gets the model's words."""
    letters = [c for c in text if c.isalpha()]
    return sum(c.isascii() for c in letters) * 5 >= len(letters) * 4


def _enough(turn: Turn) -> str | None:
    """Why a request should end here, or None."""
    if time.monotonic() > turn.until:
        return "too long"
    if turn.cost_usd >= TURN_USD:
        return "too expensive"
    return "going in circles" if turn.seen and max(turn.seen.values()) >= SAME_AGAIN else None


def with_links(reply: str, links: dict[str, str]) -> str:
    """The reply with what a tool gave to tap under it, one to a line. A small model can't be relied on to
    copy an address, so Console adds it. Left out on a speaker, which has nothing to tap."""
    if PATH.get() == PATH_VOICE:
        return reply
    return "\n\n".join([reply, *(f"[{words}]({link})" for link, words in links.items() if link not in reply)])


def path_of(data: ConsoleData, user_input: conversation.ConversationInput) -> str:
    """Where a request came from: the chat card and the suggestions run mark their own requests;
    otherwise a speaker says which it is, someone signed in is Assist in an app, and a request with
    neither is an automation or a script."""
    context = user_input.context
    if context is not None and (marked := data.via.get(context.id)):
        return marked
    if getattr(user_input, "satellite_id", None) or user_input.device_id:
        return PATH_VOICE
    if context is not None and context.user_id:
        return PATH_ASSIST
    return PATH_AUTOMATIONS


class ConsoleAgent(conversation.ConversationEntity):
    """Console's conversation agent."""

    _attr_has_entity_name = False
    _attr_name = AGENT_NAME
    _attr_supported_features = conversation.ConversationEntityFeature.CONTROL

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.data: ConsoleData = hass.data[DOMAIN]
        self._attr_unique_id = entry.entry_id
        self.entity_id = "conversation.console"
        self._first_said: Counter = Counter()  # how often Console has said its first words, by kind: they are taken in turn

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return MATCH_ALL

    async def _async_handle_message(
        self, user_input: conversation.ConversationInput, chat_log: conversation.ChatLog
    ) -> conversation.ConversationResult:
        token = PATH.set(path_of(self.data, user_input))  # every count and spend in this turn goes to its path
        clock = timings.Clock()
        ticking = timings.CLOCK.set(clock)
        began = STARTED.set(time.monotonic())
        asker = ASKER.set(user_input.context.user_id if user_input.context else None)
        chat = CHAT.set(chat_log.conversation_id)
        # Whoever started it with a Stop of its own (a chat, a run) shows it too. The rest is listed here (tasks.py).
        asked = user_input.context.id if user_input.context else None
        task = None
        if asked not in self.data.stops:
            stop = self.data.stops[asked] = Stop()
            task = self.data.tasks.begin(PATH.get(), user_input.context.user_id if user_input.context else None, stop)
        joined = self.data.overlaps.join(chat_log)
        if not joined:
            self._earlier(user_input, chat_log)
        request = self.data.overlaps.begin(chat_log)
        shared = sharing.SHARED.set(None)
        try:
            sharing.SHARED.set(await self.data.sharing.begin(
                PATH.get(), ASKER.get(), chat_log.conversation_id, user_input.text, spoken=bool(user_input.extra_system_prompt),
            ))
            result = await self._handle(user_input, chat_log)
            if this := sharing.SHARED.get():
                this.reply = str(((result.response.speech or {}).get("plain") or {}).get("speech") or "")
            return result
        finally:
            self.data.overlaps.end(request)
            if task is not None:
                self.data.stops.pop(asked, None)
                self.data.tasks.end(task)
            ASKER.reset(asker)
            CHAT.reset(chat)
            STARTED.reset(began)
            self.data.timings.finish(clock, PATH.get())
            timings.CLOCK.reset(ticking)
            PATH.reset(token)
            this = sharing.SHARED.get()
            sharing.SHARED.reset(shared)
            if this:
                this.read(chat_log.content)
                self.data.sharing.finish(this, clock.row.get("route"))

    async def _handle(
        self, user_input: conversation.ConversationInput, chat_log: conversation.ChatLog
    ) -> conversation.ConversationResult:
        started = time.monotonic()
        asked = user_input.context.id if user_input.context else None
        trail = Trail(self.data.streams.get(asked))
        TRAIL.set(trail)

        clock = timings.CLOCK.get()
        user_id = user_input.context.user_id if user_input.context else None
        stop = self.data.stops.get(asked) or Stop()
        if answered := self.data.extras.answered(user_id, user_input.text):
            try:
                return await stop.race(self._answered(user_input, chat_log, trail, *answered))
            except Stopped:
                self.data.installer.cancel_since(user_id, started)
                return self._stopped(user_input, chat_log, trail, stop, Turn(ROUTE_LOCAL), len(chat_log.content))
        if (forgot := await self.data.vault.answered(user_id, user_input.text)) is not None:  # a yes or no to forgetting a key
            return self._say(user_input, chat_log, forgot, ROUTE_LOCAL, "setup", True)
        using, what = self._waiting(user_id, chat_log.conversation_id, user_input.text) if PATH.get() == PATH_CHAT else (None, None)
        if using is not None:
            try:
                came = await using.answer(user_id, what, user_input.text, stop, trail)
            except Stopped:
                return self._stopped(user_input, chat_log, trail, stop, Turn(ROUTE_FULL), len(chat_log.content))
            turn = Turn(ROUTE_FULL if came.cost_usd else ROUTE_LOCAL, choices=came.choices, website=True, view=came.view, cost_usd=came.cost_usd)
            return self._say(user_input, chat_log, came.words, turn.route, "other", came.how != browse.FAILED, trail, turn)
        try:
            said = await stop.race(self.data.guide.answer(user_id, user_input.text))
        except Stopped:
            self.data.installer.cancel_since(user_id, started)
            return self._stopped(user_input, chat_log, trail, stop, Turn(ROUTE_LOCAL), len(chat_log.content))
        if said is not None:
            trail.step("Answered at home", "Console helps with adding things by itself: no AI, no internet.")
            turn = Turn(ROUTE_LOCAL, choices=said.choices, screen=screens.beside({"screen": said.screen}))
            return self._say(user_input, chat_log, with_links(said.words, {} if turn.screen else said.links), ROUTE_LOCAL, "setup", said.ok, trail, turn)
        if user_input.text in (wording.EXTRA_YES, wording.EXTRA_NO):  # a button from a while ago
            return self._say(user_input, chat_log, wording.EXTRA_PASSED, ROUTE_LOCAL, "setup", True)
        try:
            local = await stop.race(self._local(user_input, chat_log, trail), grace=GRACE_S, leave=True)
        except Stopped:
            return self._stopped(user_input, chat_log, trail, stop, Turn(ROUTE_LOCAL), len(chat_log.content), still=True)
        clock.note(home_ms=timings.since(started))
        if local is not None:
            return local
        self.data.plain.forget(chat_log.conversation_id)

        state = self.data.cloud_state()
        blocked = {
            "ai_off": (wording.AI_OFF_REPLY, "AI is turned off for this house"),
            "cloud_off": (wording.CLOUD_OFF_REPLY, "Cloud access is turned off for this house"),
            "over_limit": (wording.OVER_LIMIT_REPLY, "This month's allowance is used up"),
        }
        if state in blocked:
            words, why = blocked[state]
            trail.step("The cloud agent wasn't used", why)
            return self._say(user_input, chat_log, words, ROUTE_FALLBACK, "other", False)
        if PATH.get() not in features.OWN_SWITCH and not self.data.feature(features.AGENT):
            trail.step("The cloud agent wasn't used", "It is switched off under AI features")
            return self._say(user_input, chat_log, wording.AGENT_OFF_REPLY, ROUTE_FALLBACK, "other", False)
        inference = self.data.key()
        if inference is None:
            trail.step("The cloud agent wasn't used", "This house has no cloud-agent key right now")
            return self._say(user_input, chat_log, wording.NOT_LINKED_REPLY, ROUTE_FALLBACK, "other", False)

        preparing = time.monotonic()
        apis = {api.id for api in llm.async_get_apis(self.hass)}
        sunrise = LLM_API_SUNRISE in apis
        try:
            await chat_log.async_provide_llm_data(
                user_input.as_llm_context(DOMAIN),
                [LLM_API_SUNRISE if sunrise else LLM_API_ASSIST, tools.API_ID],
                PROMPT,
                user_input.extra_system_prompt,
            )
        except conversation.ConverseError as error:
            return error.as_conversation_result()
        if sunrise:
            system = chat_log.content[0]
            chat_log.content[0] = conversation.SystemContent(content=system.content + devices_block(self.hass))

        route, effort = router.first_route(user_input.text)
        # A suggestions run is Flash with thinking off, and never the stronger model (owner, 2026-11-28: "made
        # using the flash model never reasoning"). It keeps the full tool rounds: the skill reads usage and saves.
        unattended = PATH.get() == PATH_SUGGESTIONS
        if unattended:
            route, effort = ROUTE_FULL, EFFORT_FAST
        quick, strong = preferences.models(self.data)
        model = quick
        if route == ROUTE_FULL and not unattended:  # as hard as this household asked it to think
            model, effort = preferences.thinking(self.data)
            route = ROUTE_PRO if model == strong else route
        # Somebody's own pick, for their chats and calls: that model, thinking as they said, and nothing handed up for being
        # hard, so they get to know it. If it can't be reached, the house's own model takes the request.
        chosen = preferences.picked(self.data, user_id) if PATH.get() == PATH_CHAT else None
        if chosen:
            model, route = chosen[0], ROUTE_FULL if route == ROUTE_PRO else route
            effort = chosen[1] if chosen[1] != preferences.AUTO else effort
            if model != quick:
                strong = quick
        first, second = MODEL_NAMES[quick], MODEL_NAMES[strong]
        used = {_bare(call.tool_name) for content in chat_log.content for call in getattr(content, "tool_calls", None) or []}
        earlier = set().union(*(toolbox.of_tool(name) for name in used))
        groups = earlier | toolbox.for_text(user_input.text)
        eased = False
        if not (chosen and chosen[1] != preferences.AUTO) and effort == EFFORT_FULL and not earlier and "notes_and_skills" not in groups and not router.needs_thought(user_input.text):
            effort, eased = EFFORT_FAST, True  # "what's on?" needs an answer, not a think; following a skill does
        thinks = route != ROUTE_FAST and effort != EFFORT_FAST  # this will take a while, and it's known already
        if model in MUST_THINK and effort == EFFORT_FAST:
            effort = EFFORT_FULL
        turn = Turn(route=route, text=user_input.text, eased=eased, stop=stop, groups=set(toolbox.ALL) if unattended or route == ROUTE_PRO else groups)
        turn.system = chat_log.content[0].content
        turn.until = started + (TURN_S_UNATTENDED if unattended else TURN_S)
        clock.note(prepare_ms=timings.since(preparing))
        trail.step(
            "Sent to the cloud agent",
            f"{MODEL_NAMES[model]}, {wording.PICKED[effort]}: you picked this model{'' if chosen[1] == preferences.AUTO else ' and how much it thinks'}."
            if chosen
            else f"{first}, thinking off: suggested routines never use thinking or the stronger model."
            if unattended
            else f"{first}, thinking off: this reads as a plain command."
            if route == ROUTE_FAST
            else f"{first}, thinking off: this can be answered straight away."
            if effort == EFFORT_FAST
            else f"{second}, thinking hard: this house asked for the most thinking."
            if model == strong
            else f"{first}, thinking hard: this house asked for more thinking."
            if effort == EFFORT_HIGH
            else f"{first}, with a little thinking: this isn't a plain command.",
        )
        keep = turn.began = len(chat_log.content)
        began = time.time()
        stronger = (self.data.feature(features.PRO) or strong == quick) and not unattended
        turn.model = MODEL_NAMES[model] if chosen else ""
        turn.cloud = harness.for_turn(self.hass, self.data, turn, trail, strong if stronger else None)
        kind = router.first_words(user_input.text)
        if kind:
            # On a call a reply is heard when all of it is written, and a silence is longer than a wait on a screen.
            wait = FIRST_LATE_S if not thinks else 0 if user_input.extra_system_prompt else FIRST_S
            words = wording.FIRST_WORDS[kind]
            trail.first(words[self._first_said[kind] % len(words)], wait - (time.monotonic() - started), stop)
        try:
            try:
                await self._run(chat_log, inference, model, effort, turn, trail, escalate=stronger and route == ROUTE_FULL and not chosen)
            except (openrouter.ModelError, Escalate) as why:
                if isinstance(why, GaveUp):
                    raise
                if not stronger:  # the stronger model is switched off under AI features: this is where it ends
                    raise openrouter.ModelError(f"no stronger model to hand to ({why})") from why
                # Flash failed or handed it up: Pro takes the turn, from where it got to if it already did something.
                _LOGGER.info("Console: Flash gave the turn to Pro (%s)", type(why).__name__)
                self._start_over(chat_log, keep, turn, trail)
                turn.route, turn.groups = ROUTE_FULL if strong == quick else ROUTE_PRO, set(toolbox.ALL)
                turn.model = MODEL_NAMES[strong] if chosen else ""
                trail.step(
                    "Handed to the house's own model" if strong == quick else "Handed to the stronger model",
                    f"{second}: the first model asked for help with this one."
                    if isinstance(why, Escalate)
                    else f"{second}: the first model failed, so this one takes over.",
                )
                try:
                    await self._run(chat_log, inference, strong, EFFORT_FULL, turn, trail, escalate=False)
                except GaveUp:
                    raise
                except openrouter.ModelError:
                    # Neither of this house's own models could be reached: the other family's quick one has a go.
                    spare = preferences.spare(self.data)
                    self._start_over(chat_log, keep, turn, trail)
                    turn.model = MODEL_NAMES[spare] if chosen else ""
                    trail.step("Handed to the spare model", f"{MODEL_NAMES[spare]}: this house's own models didn't answer.")
                    await self._run(chat_log, inference, spare, EFFORT_FULL, turn, trail, escalate=False)
        except Cannot as said:
            del chat_log.content[keep:]
            trail.step("Can't be done from here", "This needs something Console's tools don't reach yet.")
            trail.outcome("failed")
            return self._say(
                user_input, chat_log, said.reply, turn.route, "other", True, trail, turn, topic="handoff.other"
            )
        except Stopped:
            self.data.installer.cancel_since(user_id, started)
            return self._stopped(user_input, chat_log, trail, stop, turn, keep)
        except harness.Dropped:
            return harness.dropped(self, user_input, chat_log, trail, turn, keep)
        except openrouter.LimitReached:
            self.data.limit_reached()
            del chat_log.content[keep:]
            trail.reset()
            trail.step("The cloud agent stopped", "This month's allowance is used up")
            return self._say(user_input, chat_log, wording.OVER_LIMIT_REPLY, ROUTE_FALLBACK, "other", False)
        except openrouter.KeyRejected:
            del chat_log.content[keep:]
            trail.reset()
            trail.step("The cloud agent stopped", "The model provider didn't accept this house's key")
            return self._say(user_input, chat_log, wording.NOT_LINKED_REPLY, ROUTE_FALLBACK, "other", False)
        except openrouter.ModelError as why:
            _LOGGER.warning("Console: the cloud agent failed (%s)", why)
            partway = any(getattr(content, "tool_calls", None) for content in chat_log.content[keep:])
            del chat_log.content[keep:]
            if not partway:  # what it did before it failed stays in view
                trail.reset()
            trail.step(
                "The cloud agent failed",
                "Both models gave up on this request" if stronger else "The model gave up on this request, and the stronger one is switched off",
                ok=False,
            )
            return self._say(user_input, chat_log, wording.MODEL_FAILED_PARTWAY if partway else wording.MODEL_FAILED_REPLY, turn.route, "other", False)
        finally:
            if turn.outside:  # what the search found is in the reply now, as a quote: nothing later reads it raw
                put_away(chat_log.content)
            harness.over(turn)
            trail.settled()
            if trail.first_at is not None:
                self._first_said[kind] += 1
                clock.note(first_words_ms=round((trail.first_at - started) * 1000))
            self.data.others.mark_own(began, time.time())

        category = turn.label or router.category_for_tools(turn.calls)
        topic = topics.for_turn(self._with_kinds(turn.calls), category)
        self.data.count_turn(turn.route, category, True, topic=topic)
        trail.meta(route=turn.route, cost_usd=turn.cost_usd, model_calls=turn.model_calls, **({"choices": turn.choices} if turn.choices else {}), **({"browser": turn.view} if turn.view else {}), **({"screen": turn.screen} if turn.screen else {}), **({"website": True} if turn.website else {}), **({"model": turn.model} if turn.model else {}))
        _LOGGER.debug(
            "Console turn: route=%s category=%s model_calls=%s cost=%.5f ms=%d",
            turn.route, category, turn.model_calls, turn.cost_usd, (time.monotonic() - started) * 1000,
        )  # fmt: skip
        return conversation.async_get_result_from_chat_log(user_input, chat_log)

    def _stopped(self, user_input, chat_log, trail: Trail, stop: Stop, turn: Turn, keep: int, still: bool = False) -> conversation.ConversationResult:
        """The reply after Stop. What was done stays in the chat's memory, so "undo that" and "go on" still make sense."""
        stop.worked = True
        switched, changed, open_ = done_so_far(chat_log.content[keep:])
        if not any(isinstance(content, conversation.ToolResultContent) for content in chat_log.content[keep:]):
            del chat_log.content[keep:]
        trail.step("Stopped", "You asked Console to stop. Nothing new was started after that.")
        words = wording.stopped(switched, changed, still or open_, "" if user_input.extra_system_prompt else turn.words)  # on a call, what was stopped isn't read out
        return self._say(user_input, chat_log, words, turn.route, router.category_for_tools(turn.calls), True, trail, turn)

    async def _settle(self, inference: dict[str, Any], generation: str, model: str) -> None:
        """Count what an answer cost that was cut off before it could say."""
        cost = await openrouter.cost_of(async_get_clientsession(self.hass), inference, generation)
        if cost is not None:
            self.data.add_spend(cost, model=model)

    async def _answered(self, user_input, chat_log, trail: Trail, extra: Extra, yes: bool) -> conversation.ConversationResult:
        """A yes or a no to an add-on Console just offered (extras.py). The person's own words decide, no model does."""
        if not yes:
            trail.step("You said no", "Nothing was fetched or changed.")
            return self._say(user_input, chat_log, wording.EXTRA_DECLINED, ROUTE_LOCAL, "setup", True)
        key = trail.begin(wording.extra_getting(extra.name), "You said yes, so Console gets it and sets it up.")
        came = await connect.fetch(self.hass, extra, user_input.context.user_id)
        trail.end(key, {"did": came.get("did", []), "status": came["status"]}, False)
        if screen := screens.beside(came):
            return self._say(user_input, chat_log, connect.says(came), ROUTE_LOCAL, "setup", came["ok"], trail, Turn(ROUTE_LOCAL, screen=screen))
        reply = with_links(connect.says(came), {came["link"]: came["label"]} if came.get("link") else {})
        return self._say(user_input, chat_log, reply, ROUTE_LOCAL, "setup", came["ok"])

    @staticmethod
    def _start_over(chat_log: conversation.ChatLog, keep: int, turn: Turn, trail: Trail) -> None:
        """Before another model takes a turn: a clean start, or, when tools have already run, what they did stays in
        front of it. Without that it would do the same again: a toggle back, an announcement twice."""
        turn.label = None
        if any(isinstance(content, conversation.ToolResultContent) for content in chat_log.content[keep:]):
            return
        del chat_log.content[keep:]
        turn.calls, turn.links = [], {}
        trail.reset()

    def _earlier(self, user_input: conversation.ConversationInput, chat_log: conversation.ChatLog) -> None:
        """A chat picked up where Home Assistant no longer remembers it (a restart, or a long pause):
        give the model the thread's last messages, once, at the start of a fresh chat log."""
        earlier = self.data.earlier.pop(user_input.context.id if user_input.context else None, None)
        if not earlier or len(chat_log.content) > 2:
            return
        past: list[conversation.Content] = []
        for message in earlier:
            if message.get("who") == "you":
                past.append(conversation.UserContent(content=str(message.get("text") or "")))
            else:
                past.append(conversation.AssistantContent(agent_id=self.entity_id, content=browse.as_read(message)))
        chat_log.content[1:1] = past

    async def _local(
        self, user_input: conversation.ConversationInput, chat_log: conversation.ChatLog, trail: Trail
    ) -> conversation.ConversationResult | None:
        """Home Assistant's own agent: sentence triggers (learned sentences live there), then its
        built-in intents. None when it has no confident answer."""
        matched: dict[str, str] = {}
        held = await kept.holds(self.hass, user_input.context.user_id if user_input.context else None)
        stopped: list[tuple[str, bool]] = []
        chat = chat_log.conversation_id

        def refuse(result) -> bool:
            """Notes what matched, and leaves anything that would move a lock or a garage door to an agent that asks first."""
            matched["intent"] = result.intent.name
            kind = (getattr(result, "entities", None) or {}).get("domain")
            if kind is not None and isinstance(getattr(kind, "value", None), str):
                matched["domain"] = kind.value  # "light", from "the lights": a kind of thing, never a name
            if held is not None:
                why, everything = kept.of_sentence(self.hass, result, held)
                if why:
                    stopped.append((why, everything))
                    return True  # not done: an administrator keeps it, or part of it
            return moves_guarded(self.hass, result)

        plain = None
        try:
            said = await conversation.async_handle_sentence_triggers(self.hass, user_input, chat_log)
            if said is not None:
                response = intent.IntentResponse(language=user_input.language)
                response.async_set_speech(said)
                category = "control"
                topic = "learned.run"
                self.data.plain.forget(chat)
            elif plain := await self.data.plain.answer(user_input.text, chat, user_input.as_llm_context(DOMAIN), user_input.language, held):
                turn = Turn(ROUTE_LOCAL, choices=list(plain.choices))
                trail.step("Answered at home", "Console understood it by itself: no AI, no internet.", ok=plain.ok)
                topic = topics.for_intent("HassGetState" if plain.category == "question" else "HassTurnOn", plain.domain)
                return self._say(
                    user_input, chat_log, plain.words, ROUTE_LOCAL, "status" if plain.category == "question" else "control", plain.ok, trail, turn, topic=topic,
                    done=plain.category == "control" and plain.domain is not None and not plain.kept,
                )
            else:
                response = await conversation.async_handle_intents(
                    self.hass, user_input, chat_log, intent_filter=refuse
                )
                category = router.category_for_intent(matched.get("intent"))
                kinds = [state.domain for state in getattr(response, "matched_states", None) or []]
                topic = topics.for_intent(matched.get("intent"), kinds or matched.get("domain"))
                if response is not None and "GetState" in matched.get("intent", "") and not kinds and not getattr(response, "unmatched_states", None):
                    response = None  # "are all the doors locked?" is not a yes when it knows of no doors
                if response is not None:
                    self.data.plain.about(chat, about(response))
        except Exception:  # noqa: BLE001 (whatever the local agent trips on, the cloud agent gets the turn)
            _LOGGER.exception("Console: the local agent failed")
            return None
        if stopped and (stopped[0][1] or self.data.cloud_state() not in ("ok", "near_limit")):
            trail.step("Not done", "An administrator of this house keeps that for themselves.")
            return self._say(user_input, chat_log, stopped[0][0], ROUTE_LOCAL, category, True)
        if response is None and stopped:  # some of it is anyone's: the cloud agent does that part, held to the same rules
            trail.step("Tried at home first", "Part of that is kept for administrators, so it needs sorting out.")
            return None
        if response is None:
            trail.step("Tried at home first", "Home Assistant's own agent didn't recognise this sentence.")
            return None
        if response.response_type is intent.IntentResponseType.ERROR and self.data.cloud_state() in ("ok", "near_limit"):
            trail.step("Tried at home first", "Home Assistant recognised it but couldn't do it.", ok=False)
            return None  # matched but couldn't do it: let the cloud agent work out why
        speech = (response.speech.get("plain") or {}).get("speech") or ""
        chat_log.async_add_assistant_content_without_tools(
            conversation.AssistantContent(agent_id=user_input.agent_id, content=speech)
        )
        ok = response.response_type is not intent.IntentResponseType.ERROR
        if not ok:
            trail.outcome("failed")
        elif category == "control" and (said is None or said.strip(" .!").casefold() == "done"):  # a sentence of the house's own may have more to say
            trail.outcome("done")
        self.data.count_turn(ROUTE_LOCAL, category, ok, topic=topic)
        trail.step(
            "Answered at home",
            "A sentence this house learned: no AI, no internet."
            if said is not None
            else "Home Assistant's own agent recognised it: no AI, no internet.",
        )
        trail.meta(route=ROUTE_LOCAL, cost_usd=0.0, model_calls=0)
        return conversation.ConversationResult(response=response, conversation_id=chat_log.conversation_id)

    def _with_kinds(self, calls: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
        """The same calls, with the kind of thing ("light") filled in where an intent tool was given only
        a name: the label is by kind, and the name goes no further than this lookup."""
        out = []
        for name, args in calls:
            named = args.get("name")
            if name.rsplit("__", 1)[-1].startswith("Hass") and not args.get("domain") and isinstance(named, str):
                wanted = named.casefold()
                kind = next((s.domain for s in self.hass.states.async_all() if s.name.casefold() == wanted), None)
                if kind:
                    args = args | {"domain": kind}
            out.append((name, args))
        return out

    def _ask(self, chat_log: conversation.ChatLog, turn: Turn, trail: Trail, question: str) -> None:
        """The turn ends with a question to the person. What was done before it stays in the chat's memory."""
        trail.outcome("asks")
        if turn.outside:
            question = search.said(question)
        chat_log.async_add_assistant_content_without_tools(conversation.AssistantContent(agent_id=self.entity_id, content=question, native=WEBSITE if turn.website else None))

    def _say(
        self,
        user_input: conversation.ConversationInput,
        chat_log: conversation.ChatLog,
        words: str,
        route: str,
        category: str,
        ok: bool,
        trail: Trail | None = None,
        turn: Turn | None = None,
        topic: str = topics.NOTHING,
        done: bool = False,
    ) -> conversation.ConversationResult:
        if (running := TRAIL.get()) is not None and (how := "failed" if not ok else "asks" if turn and turn.choices else "done" if done else None):
            running.outcome(how)
        if turn is not None and turn.outside:  # words begun after reading the web (a request that was stopped or dropped): nothing in them to tap
            words = search.said(words)
        chat_log.async_add_assistant_content_without_tools(
            conversation.AssistantContent(agent_id=user_input.agent_id, content=words, native=WEBSITE if turn and turn.website else None)
        )
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(words)
        self.data.count_turn(route, category, ok, topic=topic)
        if trail is not None and turn is not None:
            trail.meta(route=route, cost_usd=turn.cost_usd, model_calls=turn.model_calls, **({"choices": turn.choices} if turn.choices else {}), **({"browser": turn.view} if turn.view else {}), **({"screen": turn.screen} if turn.screen else {}), **({"website": True} if turn.website else {}), **({"model": turn.model} if turn.model else {}))
        return conversation.ConversationResult(response=response, conversation_id=chat_log.conversation_id)

    def _waiting(self, user_id: str | None, chat: str, text: str) -> tuple[browse.Browsers | None, str | None]:
        """What a message means to the website or the app that waits for this person in this chat: which of the two, and
        what it is to it. The one that asked last is asked first, so a yes never goes to an older question."""
        both = sorted((self.data.browsers, self.data.phones), key=lambda using: using.asked_at(user_id), reverse=True)
        found = [(using, what) for using in both if (what := using.answered(user_id, chat, text))]
        return next((one for one in found if one[1] != "gone"), found[0] if found else (None, None))

    async def _run(
        self,
        chat_log: conversation.ChatLog,
        inference: dict[str, Any],
        model: str,
        effort: str,
        turn: Turn,
        trail: Trail,
        *,
        escalate: bool,
    ) -> None:
        """Model calls and tool calls until the model answers in words."""
        session = async_get_clientsession(self.hass)
        clock, shared = timings.CLOCK.get(), sharing.SHARED.get()
        schemas: dict[str, dict[str, Any]] = {}
        if chat_log.llm_api:
            serializer = chat_log.llm_api.custom_serializer
            schemas = {tool.name: _tool_schema(tool, serializer) for tool in chat_log.llm_api.tools}
        rounds = MAX_TOOL_ROUNDS if turn.route == ROUTE_FAST else MAX_TOOL_ROUNDS_FULL
        for n in range(rounds):
            enough = _enough(turn) or ("too many steps" if n == rounds - 1 and turn.route != ROUTE_FAST else None)
            offered = [schema for name, schema in schemas.items() if toolbox.offered(_bare(name), turn.groups) and (not turn.outside or _bare(name) == "search")]
            offered += [CANNOT_TOOL, ASK_TOOL]
            if escalate and not turn.outside:
                offered.append(ESCALATE_TOOL)
            if enough:
                offered, turn.until = [], 0.0  # and if this call fails, whoever is asked next only wraps up too
                _LOGGER.warning("Console: a request was wrapped up early (%s)", enough)
                trail.step("Stopped there", f"It had gone on long enough ({enough}).")
            if n == STILL_GOING and turn.eased and turn.route == ROUTE_FULL:
                effort = EFFORT_FULL  # more to it than it looked
            chat_log.content[0] = conversation.SystemContent(content=toolbox.instructions(turn.system, turn.groups))
            messages = _messages(chat_log.content)
            if shared:
                shared.read(chat_log.content)
            if enough:
                messages.append({"role": "user", "content": WRAP_UP})
            gate = LabelGate()
            generation: list[str] = []
            turn.words = ""

            def on_delta(kind: str, piece: str, gate: LabelGate = gate, generation: list[str] = generation) -> None:
                if kind == "id":
                    generation.append(piece)
                elif kind == "thinking":
                    trail.thinking(piece)
                elif kind == "tool":  # what these two mean is known from the name: the words are still being written
                    if piece in (ASK, CANNOT):
                        trail.outcome("asks" if piece == ASK else "failed")
                elif shown := gate.feed(piece):
                    turn.words += shown
                    trail.text(shown)

            asked = time.monotonic()
            try:
                async with asyncio.timeout(WRAP_UP_S if enough else max(WRAP_UP_S, turn.until - time.monotonic())):
                    done = await turn.stop.race((turn.cloud.complete if turn.cloud else openrouter.complete)(
                        session, inference, model, messages, offered, effort,
                        timeout_s=MODEL_TIMEOUT_HIGH_S if effort in (EFFORT_MEDIUM, EFFORT_HIGH) else MODEL_TIMEOUT_S,
                        on_delta=on_delta if trail.live else None,
                        chat=chat_log.conversation_id,
                    ))
            except Exception as error:
                if shared:
                    shared.model(asked, model, effort, messages, offered, error="no answer in time" if isinstance(error, TimeoutError) else str(error)[:200] or type(error).__name__)
                if isinstance(error, TimeoutError):
                    raise openrouter.ModelError("no answer in time") from error
                if isinstance(error, Stopped) and generation:
                    self.hass.async_create_background_task(self._settle(inference, generation[0], model), "console: what a stopped answer cost")
                raise
            clock.model(model=model, effort=effort, ms=timings.since(asked), tools=len(offered), **done.stats)
            if shared:
                shared.model(asked, model, effort, messages, offered, done)
            turn.model_calls += 1
            turn.cost_usd += done.cost_usd
            self.data.add_spend(done.cost_usd, model=model)
            if done.thinking and not trail.live:
                trail.thinking(done.thinking)
            calls: list[llm.ToolInput] = []
            question, last = "", None  # `last`: what it said about whether this is all of it
            for call in done.message.get("tool_calls") or []:
                function = call.get("function") or {}
                try:
                    args = json.loads(function.get("arguments") or "{}")
                except ValueError as error:
                    raise openrouter.ModelError("tool arguments weren't JSON") from error
                if function.get("name") in (ESCALATE, CANNOT):  # Console's own two: every other tool is counted in guard.py
                    metrics.tool(self.data, DOMAIN, function["name"], None, None, False, ASKER.get())
                if function.get("name") == ESCALATE:
                    raise Escalate
                if function.get("name") == CANNOT:
                    raise Cannot(wording.cannot(args if isinstance(args, dict) else {}))
                if function.get("name") == ASK:
                    question = str((args if isinstance(args, dict) else {}).get("question") or "").strip()
                    if not question:
                        raise openrouter.ModelError("a question with no words")
                    continue
                if _bare(function["name"]) == "act" and isinstance(args, dict) and FINISHES in args:
                    last = args.pop(FINISHES) is True and last is not False
                calls.append(llm.ToolInput(id=call["id"], tool_name=function["name"], tool_args=args))
                turn.calls.append((function["name"], args if isinstance(args, dict) else {}))
            if turn.outside:  # whatever a page talked it into, the house's tools aren't its to use any more
                calls = [call for call in calls if _bare(call.tool_name) == "search"]
            text = done.message.get("content") or None
            if enough and calls:  # it was given none
                raise GaveUp("too many tool rounds")
            if question and not calls:
                self._ask(chat_log, turn, trail, question)
                return
            if not calls:
                if not text:
                    raise openrouter.ModelError("empty answer")
                reply, turn.label = router.split_label(text)
                reply = with_links(search.said(reply) if turn.outside else reply, turn.links)
                chat_log.async_add_assistant_content_without_tools(
                    conversation.AssistantContent(agent_id=self.entity_id, content=reply, native=WEBSITE if turn.website else None)
                )
                return
            if text:
                trail.said(router.split_label(text)[0])
            browsing = [call for call in calls if _bare(call.tool_name) in USING]
            if browsing:  # it ends the request, so whatever else was wanted comes first, by itself
                calls = [call for call in calls if call not in browsing] or browsing[:1]
            keys = [trail.begin(*tool_step(_bare(call.tool_name), call.tool_args)) for call in calls]
            running = time.monotonic()
            results: list[conversation.ToolResultContent] = []

            async def use(calls: list[llm.ToolInput] = calls, results: list[conversation.ToolResultContent] = results) -> None:
                async for result in chat_log.async_add_assistant_content(
                    conversation.AssistantContent(agent_id=self.entity_id, content=None, tool_calls=calls)
                ):
                    results.append(result)

            turn.words = ""
            try:
                async with asyncio.timeout(max(TOOL_S, turn.until - running) if calls != browsing[:1] else BROWSE_WHOLE_S):
                    await turn.stop.race(use(), grace=GRACE_S, leave=True)
            except TimeoutError as error:
                if shared:
                    shared.tools(running, calls, results)
                raise GaveUp("a tool didn't come back") from error
            except Stopped:
                if shared:
                    shared.tools(running, calls, results)
                back = {result.tool_call_id for result in results}
                for call in calls if any(getattr(content, "tool_calls", None) is calls for content in chat_log.content) else ():
                    if call.id not in back:  # a call has to have an answer, or this chat's next request is refused
                        chat_log.content.append(conversation.ToolResultContent(
                            agent_id=self.entity_id, tool_call_id=call.id, tool_name=call.tool_name,
                            result=llm.ToolResult(data={"stopped": "the person pressed Stop before this answered; it may still happen"}, error=True),
                        ))
                raise
            turn.seen.update({
                f"{call.tool_name} {json_dumps(call.tool_args)} {json_dumps(result.result.data)}"
                for call, result in zip(calls, results, strict=False)
                if _bare(call.tool_name) != "act" and not _bare(call.tool_name).startswith("Hass")  # "blink the lights five times" isn't a circle
            })  # fmt: skip
            names = [_bare(call.tool_name) for call in calls]
            clock.tool(names, timings.since(running), any(result.result.error for result in results))
            if shared:
                shared.tools(running, calls, results)
            for call, name in zip(calls, names, strict=True):
                turn.groups |= {str(call.tool_args.get("kind"))} & toolbox.ALL if name == toolbox.MORE else toolbox.of_tool(name)
            for key, result in zip(keys, results, strict=False):
                shown = result.result.data
                found = _bare(result.tool_name) == "search" and isinstance(shown, dict) and "quote" in shown
                trail.end(key, None if found or isinstance(shown, dict) and "say" in shown and browsing else shown, bool(result.result.error))
                if _bare(result.tool_name) in ("connect", "screen", "vault") and (screen := screens.beside(shown)):
                    turn.screen = screen  # shown under the reply, in the chat: what's asked there never comes back here
                    chat_log.content[chat_log.content.index(result)] = replace(result, result=llm.ToolResult(data={k: v for k, v in shown.items() if k != "screen"}, error=False))
                elif _bare(result.tool_name) in ("connect", "vault") and isinstance(result.result.data, dict) and result.result.data.get("link"):
                    turn.links[result.result.data["link"]] = result.result.data["label"]
                elif (_bare(result.tool_name) == "connect" and isinstance(shown, dict) and turn.screen and turn.screen.get("show") == "setup"
                      and shown.get("service") == turn.screen.get("title") and shown.get("status") in ("done", "stopped")):
                    turn.screen = None  # the setup that screen asked for went on without it (answered from the house's keys): nothing is left to ask
                if found:  # it has read other people's words now. The links under the reply are Console's own, from the search.
                    turn.outside = turn.website = True
                    for source in shown["sources"]:
                        if len(turn.links) < search.SOURCES:
                            turn.links.setdefault(source["url"], source["site"])
            if asks := next((asked for result in results if (asked := ask_first(result))), None):
                # What an add-on is and can do is said in Console's own words, and the turn ends there: the yes is the person's.
                ask, turn.choices = asks
                trail.outcome("asks")
                turn.label = "control" if any(_bare(result.tool_name) == "app" for result in results) else "setup"
                chat_log.async_add_assistant_content_without_tools(conversation.AssistantContent(agent_id=self.entity_id, content=ask))
                return
            if browsing and calls == browsing[:1] and results and isinstance(results[0].result.data, dict) and "say" in results[0].result.data:
                # What a website had a hand in is never read by the agent that holds the house's tools: the request ends here.
                came = results[0].result.data
                at = chat_log.content.index(results[0])
                if came["how"] == browse.DONE and came.get("kept"):
                    # It was sent for a key and kept one (vault.py). The request goes on with what Console itself says was kept,
                    # and with nothing the website or its agent said: those words never reach the agent with the house's tools.
                    chat_log.content[at] = replace(results[0], result=llm.ToolResult(data={"ended": came["how"], "kept": came["kept"], "note": wording.BROWSER_KEPT_NOTE}, error=False))
                    turn.cost_usd += came["cost_usd"]
                    continue
                turn.choices, turn.view, turn.label, turn.website = came["choices"], came["view"], "other", True
                chat_log.content[at] = replace(results[0], result=llm.ToolResult(data={"ended": came["how"], "note": "the person was told the answer"}, error=False))
                turn.cost_usd += came["cost_usd"]
                if came["how"] != browse.DONE:
                    trail.outcome(came["how"])
                switched, changed, _still = done_so_far(chat_log.content[turn.began:])
                also = [f"{'; '.join(switched)}."] if switched else []
                also += [f"I changed {' and '.join(changed)}."] if changed else []
                chat_log.async_add_assistant_content_without_tools(conversation.AssistantContent(agent_id=self.entity_id, content="\n\n".join([*also, came["say"]]), native=WEBSITE))
                return
            if went_wrong(calls, results):
                trail.outcome("failed")  # heard at once, while the model finds the words for what happened
            elif question:
                self._ask(chat_log, turn, trail, question)
                return
            # A plain command is all there is unless the model says otherwise; anything longer has to be said to be.
            whole = last is not False if turn.route == ROUTE_FAST else last is True and in_english(turn.text)
            if whole and (reply := confirmed_reply(calls, results)):
                turn.label = "control"
                rows = [row for result in results for row in result.result.data["results"]]
                trail.outcome("done")
                if turn.route == ROUTE_FAST and self.data.learned.observe(turn.text, calls, rows):
                    reply += " " + wording.LEARNED
                trail.step("Answered from the read-back", "Every device confirmed the change, so no second model call was needed.")
                chat_log.async_add_assistant_content_without_tools(
                    conversation.AssistantContent(agent_id=self.entity_id, content=reply)
                )
                return
        raise openrouter.ModelError("too many tool rounds")
