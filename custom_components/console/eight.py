"""The eight tools Console's agent sees: `look`, `act`, `change`, `guide`, `notes`, `search`, `hand_off` and `ask`.

A model reads every tool's description on every call, and picks badly from a long list. So it gets the same short list
on every request, and each call is turned here into one call of a tool underneath (Sunrise's, and Console's own in
tools.py): that is where who may do it, the yes it needs, the read-back, undo and the counting are, and none of that
changes. What the first five mean is Sunrise's to say (general.py is a copy of its file; a test holds them equal).
Console's own abilities are the rows of `OPS`: a new one is a row, and never a ninth tool.

The chat's memory holds the calls as they were made underneath, which is what the rest of Console reads (the trail,
topics, Stop, "undo that"). The model is shown its own words (`Spoken`, `said_back`). The name of a tool underneath
still works when a model says it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import json
import re
from typing import Any

from homeassistant.helpers import llm

from .general import ACT, CHANGE, FIELDS, GUIDE, GUIDE_SAYS, GUIDES, LOOK, NOTES, NOTES_SAYS, OPS as SUNRISE, Call, General, Op, Tell

SEARCH, HAND_OFF, ASK = "search", "hand_off", "ask"
NAMES = (LOOK, ACT, CHANGE, GUIDE, NOTES, SEARCH, HAND_OFF, ASK)
HOW_TO = "how_to"  # tools.HowToTool: answers a call that only needed to be told something
QUESTION, CANT = "question", "cant"  # the two kinds of `ask` that end the request (conversation.py)

_PLAY = {"what": "a name, or a uri from music_search", "artist": "", "album": "", "kind": "track, album, artist, playlist, radio, podcast or audiobook",
         "volume": "0 to 100", "mode": "play, replace, next or add", "radio": "true for more like it afterwards"}
_KEY = {"kind": "login, key or note", "site": "the website it's for", "username": "the account's username, if known"}

OPS: tuple[Op, ...] = (
    Op(LOOK, "time", "GetDateTime", does="the date and time now"),
    Op(LOOK, "speakers", "music", {"op": "speakers"}, does="what can play music, and what's on"),
    Op(LOOK, "music_search", "music", {"op": "search"}, called="query", takes={"artist": "", "kind": _PLAY["kind"]}, does="name = what to find"),
    Op(LOOK, "music_library", "music", {"op": "library"}, called="query", takes={"kind": "playlist, album, artist or track", "favorites": "true: only those"}, does="the household's own music"),
    Op(LOOK, "queue", "music", {"op": "queue"}, called="room", does="what plays next; name = the room"),
    Op(LOOK, "app_abilities", "app", {"op": "list"}, called="name", takes={"room": "its room"}, does="what a device's own app can do beyond switching it, for act's app.run"),
    Op(LOOK, "dashboards", "dashboard", {"op": "list"}, called="title", takes={"url": "its address"}, named={"op": "get"}, does="name = one's title, for its whole config"),
    Op(LOOK, "settings", "settings", {"op": "list"}, does="Console's own, with their choices"),
    Op(LOOK, "console", "about", does="Console itself: plan, credits, what it can and can't do, how the box is. Read it before answering about Console"),
    Op(LOOK, "speed", "timings", takes={"days": "how far back", "recent": "how many one by one"}, does="how long things take"),
    Op(LOOK, "chats", "chat_history", takes={"days": "only the last days", "limit": "how many messages"}, does="this person's earlier chats with you"),
    Op(LOOK, "keys", "vault", {"op": "list"}, does="the keys and passwords the house holds, never the secrets"),
    # --- act
    Op(ACT, "music.play", "music", {"op": "play"}, called="room", takes=_PLAY),
    Op(ACT, "music.move", "music", {"op": "move"}, called="room", takes={"to": "the speaker to move it to"}),
    Op(ACT, "music.control", "music", {"op": "control"}, called="room", takes={"action": "", "volume": "", "seconds": ""}),
    Op(ACT, "app.run", "app", {"op": "run"}, called="name", takes={"room": "", "action": "", "args": ""}, asks_yes=True),
    # --- change
    Op(CHANGE, "service.connect", "connect", called="what", needs=("what",),
       takes={"fill": "fields of its setup page answered from the house's keys: {field: \"vault:<id>\"}, never a value"},
       does="set up a service, an account, a brand of device or the person's own phone, by the name they said. It goes as far as it can by itself"),
    Op(CHANGE, "dashboard.create", "dashboard", {"op": "create"}, called="title", needs=("title",), takes={"rooms": "room names whose things go on it", "entity_ids": "more things to show"},
       does="a dashboard of tiles; anything richer is dashboard.save"),
    Op(CHANGE, "dashboard.check", "dashboard", {"op": "check"}, needs=("config",), takes={"config": "the whole Lovelace config, {views: [...]}"}, does="try a config and save nothing"),
    Op(CHANGE, "dashboard.save", "dashboard", {"op": "save"}, called="title", needs=("config",), takes={"config": "the whole Lovelace config, {views: [...]}", "url": "an existing one's address; left out, it's a new one"},
       does="write a whole dashboard: maps, graphs, gauges, conditional cards, stacks, markdown. Look at an existing one first and save all of it, edited, with entity ids that exist"),
    Op(CHANGE, "dashboard.remove", "dashboard", {"op": "remove"}, called="title", needs=("title",), does="remove one Console made"),
    Op(CHANGE, "dashboard.undo", "dashboard", {"op": "undo"}, called="change_id", needs=("change_id",), does="put back what a save replaced"),
    Op(CHANGE, "setting.set", "settings", {"op": "set"}, called="setting", needs=("setting", "value"), takes={"value": "the new value"},
       does="change Console itself; look about=settings has the names and choices. Say what it was, and that they can have it back"),
    Op(CHANGE, "key.make", "vault", {"op": "generate"}, called="label", needs=("label",), takes=_KEY, does="make a password nobody has seen, for an account being created"),
    Op(CHANGE, "key.forget", "vault", {"op": "forget"}, called="id", needs=("id",), does="remove a key; Console asks the person itself, so add nothing"),
    Op(CHANGE, "key.roll", "vault", {"op": "roll"}, called="id", needs=("id",), takes={"from": "vault:<id> of the entry that holds the new secret"},
       does="after a key was replaced: give it to everything in the house that uses it"),
    Op(CHANGE, "sign_ins.forget", "browse", {"op": "erase_sign_ins"}, does="forget the websites Console is signed in to for this person"),
)  # fmt: skip
GENERAL = General([*SUNRISE, *OPS])
_NOT_IN_OPS = ("act", "get_skill", "list_skills", "memory_read", "memory_list", "memory_write", "memory_delete", "behavior_log", "behavior_revert",
               "search", "browse", "phone", "screen", "vault", HOW_TO)  # fmt: skip
UNDER = frozenset({op.tool for op in (*SUNRISE, *OPS)} | set(_NOT_IN_OPS))  # every other tool (another integration's) is shown as it is
_OWN = frozenset({op.tool for op in OPS} - {"app"})  # these take no `confirmed`: where a yes is needed, Console asks for it itself

ACT_MORE = (
    " For music and speakers, entity_ids is the room or the speaker by name: action=music.play with data {what, artist, album, kind, volume 0-100, mode, radio}, in one call; "
    "music.move with {to}; music.control with {action: pause, resume, stop, next, previous, shuffle_on, shuffle_off, repeat_off, repeat_all, repeat_one, mute, unmute, volume, "
    "seek; volume; seconds}."
)
ACT_APP = " action=app.run, with the device's name in entity_ids and data {action, args, room}, does what look about=app_abilities lists."
ACT_ALONE = "Do something in the house now, and read it back: CHECKED means it was seen to happen."
CHANGE_MORE = " service.connect is for anything new: its question or button shows under your reply by itself, so never write a link and never ask for a code or password."
HAND_OFF_SAYS = (
    "Give a job on a website{app} to an agent of its own, which the person can watch in the chat. Only for getting something done there (an order, a booking, a form, "
    "something in an account), never to look something up: that is search.{app_when} It knows nothing but task: say the whole job in one to four sentences, with "
    "the website{or_app}, the details they gave you, and nothing about the house or its people that isn't needed. Never a password, code or card number: it signs in with what the "
    "house's keys hold and asks the person itself before money, terms or a new account. Your turn ends with its answer, so do everything else first."
)
ASK_SAYS = (
    "Turn to the person. kind=question: the one thing you need to go on and no tool can tell you, or a yes to something risky; words is the question, and your turn ends with it. "
    "kind=cant: it takes a person, or something you can't reach (the router's own pages, a shell, files or programs on the box): why, found, and up to five plain steps they can "
    "do, with nothing to look up. Only after trying your own tools.{screens}"
)
ASK_SCREENS = (
    " The rest put a screen under your reply, for what they change or type themselves; name says which. kind=device: one device's name, room and parts. kind=options: a service's "
    "own settings (change=settings, sign_in or connection). kind=app: an app's settings."
)
ASK_SECRET = " kind=secret: a box for a password or key the house needs (secret=login or key, site, username); you never see it, and write vault:<id> where it goes."


@dataclass(slots=True)
class Spoken(llm.ToolInput):
    """A call of a tool underneath, with how the model put it."""

    said: tuple[str, dict[str, Any]] | None = None


def bare(name: str) -> str:
    """A tool's own name, without the prefix Home Assistant adds when several APIs are merged."""
    return name.rsplit("__", 1)[-1]


def _field(what: str, kind: type | list) -> dict[str, Any]:
    return {"type": {str: "string", bool: "boolean", dict: "object", list: "array"}[kind]} | ({"items": {"type": "string"}} if kind is list else {}) | ({"description": what} if what else {})


def _spec(name: str, says: str, fields: dict[str, dict[str, Any]], required: Iterable[str] = ()) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": says, "parameters": {"type": "object", "properties": fields, "required": list(required)}}}


class Eight:
    """The eight over the tools one person's request has."""

    def __init__(self, tools: Iterable[llm.Tool], schema: Callable[[llm.Tool], dict[str, Any]], phone: bool = False) -> None:
        self._full: dict[str, str] = {}
        self.specs: dict[str, dict[str, Any]] = {}
        under: dict[str, llm.Tool] = {}
        others: list[llm.Tool] = []
        for tool in tools:
            name = bare(tool.name)
            if name in UNDER:
                self._full.setdefault(name, tool.name)
                under.setdefault(name, tool)
            else:
                others.append(tool)
        self.have = frozenset(under)
        for spec in self._eight(under, schema, phone):
            self.specs[spec["function"]["name"]] = spec
        for tool in others:
            self.specs[tool.name] = schema(tool)

    def _eight(self, under: dict[str, llm.Tool], schema: Callable[[llm.Tool], dict[str, Any]], phone: bool) -> Iterable[dict[str, Any]]:
        have = self.have
        for name, says, key in ((LOOK, GENERAL.look_says(have), "about"), (CHANGE, GENERAL.change_says(have) + (CHANGE_MORE if "connect" in have else ""), "do")):
            if names := GENERAL.names(name, have):
                fields = {field: _field(what, kind) for field, (what, _, kind) in FIELDS[name].items()}
                fields[key]["enum"] = names
                yield _spec(name, says, fields, [key])
            if name == LOOK and (act := self._act(under, schema)):
                yield act
        if "get_skill" in have:
            yield _spec(GUIDE, GUIDE_SAYS, {field: _field(what, kind) for field, (what, _, kind) in FIELDS[GUIDE].items()})
        if "memory_read" in have:
            yield _spec(NOTES, NOTES_SAYS, {field: _field(what, kind) for field, (what, _, kind) in FIELDS[NOTES].items()}, ["op"])
        if HOW_TO in have:  # Console's own are there. What this request can't use says why when it's asked for
            from .search import SearchTool  # noqa: PLC0415 (it imports Home Assistant's web parts)

            yield {"type": "function", "function": schema(SearchTool())["function"] | {"name": SEARCH}}
            app = {"app": ", or in a smart-home maker's app on the house's own phone," if phone else "", "or_app": " or the app" if phone else "",
                   "app_when": " An app (to=app) is for a device of the house's, when look and act can't do it." if phone else ""}
            yield _spec(HAND_OFF, HAND_OFF_SAYS.format(**app),
                        {"to": _field("", str) | {"enum": ["website", "app"] if phone else ["website"]}, "task": _field("the whole job, for someone who has seen nothing of this chat", str)}, ["to", "task"])
        kinds = [QUESTION, CANT, *(["device", "options", "app"] if "screen" in have else []), *(["secret"] if have & {"vault", "screen"} else [])]
        fields = {"kind": _field("", str) | {"enum": kinds}, "words": _field("question: one short question, in the language they used", str),
                  "why": _field("cant: why, in a few plain words the person would use", str), "found": _field("cant: what you checked and found that helps them, in one sentence", str),
                  "steps": _field("cant: what they can do themselves. Leave out when you aren't sure", list)}
        if len(kinds) > 2:
            fields |= {"name": _field("the device, the service, the app, or what the secret is for, by name; never an id", str), "room": _field("device: its room, when two share a name", str),
                       "change": _field("options: settings, sign_in or connection", str), "secret": _field("secret: login or key", str),
                       "site": _field("secret: the website or service it's for", str), "username": _field("secret: the account name, if known", str)}
        yield _spec(ASK, ASK_SAYS.format(screens=(ASK_SCREENS if "screen" in have else "") + (ASK_SECRET if "secret" in kinds else "")), fields, ["kind"])

    def _act(self, under: dict[str, llm.Tool], schema: Callable[[llm.Tool], dict[str, Any]]) -> dict[str, Any] | None:
        named = GENERAL.names(ACT, self.have)
        more = (ACT_MORE if "music" in self.have else "") + (ACT_APP if "app" in self.have else "")
        if "act" in under:
            spec = schema(under["act"])["function"]
            takes = json.loads(json.dumps(spec.get("parameters") or {}).replace("from house_map", "from look"))  # Sunrise before 0.12
            return {"type": "function", "function": spec | {"name": ACT, "description": spec.get("description", "") + more, "parameters": takes}}
        if not named:
            return None
        return _spec(ACT, ACT_ALONE + more, {"action": _field("", str) | {"enum": named}, "entity_ids": _field("the room, speaker or device, by name", list),
                                             "data": _field("what it takes", dict), "confirmed": _field("the person said yes to exactly this", bool)}, ["action"])  # fmt: skip

    # --- from what the model says to a call underneath ---

    def turned(self, call_id: str, name: str, args: dict[str, Any]) -> Spoken:
        """The one call underneath that a call of the model's comes down to."""
        said = (name, dict(args))
        if name in (HAND_OFF, ASK):
            found: Call | Tell | None = self._hand_off(args) if name == HAND_OFF else self._ask(args)
        else:
            found = GENERAL.resolve(name, args, self.have)
        if isinstance(found, Tell) and name in (LOOK, CHANGE) and (gone := GENERAL.named(name, args, UNDER)) and gone.tool not in self.have:
            found = Call(HOW_TO, {"missing": gone.tool})  # it's a thing Console does, and not for this person, here, now
        if isinstance(found, Call):
            if found.tool in _OWN:
                found.args.pop("confirmed", None)
            if found.tool not in self.have:
                found = Call(HOW_TO, {"missing": found.tool})
        elif isinstance(found, Tell):
            found = Call(HOW_TO, {"tell": found.words})
        else:  # Sunrise's act as it is, another integration's tool, or one underneath called by its own name
            tool = bare(name)
            if tool == SEARCH and SEARCH not in self.have:
                found = Call(HOW_TO, {"missing": SEARCH})
            else:
                return Spoken(id=call_id, tool_name=self._full.get(tool, name), tool_args=args, said=said)
        return Spoken(id=call_id, tool_name=self._full.get(found.tool, found.tool), tool_args=found.args, said=said)

    @staticmethod
    def _hand_off(args: dict[str, Any]) -> Call:
        task = str(args.get("task") or "")
        return Call("phone", {"task": task}) if str(args.get("to")) in ("app", "phone") else Call("browse", {"op": "use", "task": task})

    def _ask(self, args: dict[str, Any]) -> Call | Tell:
        kind, name = str(args.get("kind") or ""), str(args.get("name") or "")
        if kind == "secret":
            a_key = args.get("secret") == "key"
            about = {k: str(args[k]) for k in ("site", "username") if args.get(k)}
            if "vault" in self.have:
                return Call("vault", {"op": "ask", "label": name, "kind": "key" if a_key else "login"} | about)
            return Call("screen", {"show": "secret", "name": name, "kind": "key" if a_key else "password"} | about)
        if kind in ("device", "options", "app"):
            return Call("screen", {"show": kind, "name": name} | {k: str(args[k]) for k in ("room", "change") if args.get(k)})
        return Tell({"error": "kind is question, cant, device, options, app or secret"})


def underneath(name: str, args: Any) -> tuple[str, dict[str, Any]] | None:
    """What a call of one of Sunrise's general tools comes down to, for counting one that another agent made."""
    found = _SUNRISES.resolve(name, args, _EVERYTHING)
    return (found.tool, found.args) if isinstance(found, Call) else (HOW_TO, {}) if isinstance(found, Tell) else None


_SUNRISES, _EVERYTHING = General(), frozenset(op.tool for op in SUNRISE)


# --- what a tool underneath says, as the model is told it ------------------------------------------------------------

_LAYER = {  # what Sunrise's guides call Console's own tools, as they are here
    "connect": "`change` do=service.connect", "screen": "`ask` with kind=device, options, app or secret", "vault": "`ask` kind=secret", "dashboard": "`change` do=dashboard.create",
    "music": "`act` action=music.play", "about": "`look` about=console", "browse": "`hand_off`", "phone": "`hand_off` to=app", "settings": "`change` do=setting.set", "chat_history": "`look` about=chats",
}  # fmt: skip
_RENAMED = {  # and what an older guide calls Sunrise's
    "house_map": "`look` about=house", "audit": "`look` about=audit", "network_check": "`look` about=network", "diagnose_device": "`look` about=problems", "usage": "`look` about=usage",
    "changes": "`look` about=changes", "fix_device": "`change` do=device.reconnect", "registry_edit": "`change` do=thing.rename, thing.move", "discovered": "`look` about=found",
    "routine": "`change` do=routine.save", "backup": "`change` do=backup.create", "update": "`change` do=update.install", "house_rules": "`change` do=rule.add",
}  # fmt: skip
_TICKED = re.compile(rf"`({'|'.join((*_LAYER, *_RENAMED))})`")
_WITH_OP = re.compile(r"`([a-z_]+)`\s+op=([a-z_]+)")


def in_guides(text: str) -> str:
    """A guide, or Sunrise's rules, in the names used here: it may be an older one, or a household's own copy of one."""
    def op(found: re.Match[str]) -> str:
        row = next((o for o in (*SUNRISE, *OPS) if o.tool == found[1] and o.fixed.get("op") == found[2] and o.general != ACT), None)
        return f"`{row.general}` {'about=' if row.general == LOOK else 'do='}{row.name}" if row else found[0]

    text = _WITH_OP.sub(op, text)
    text = _TICKED.sub(lambda m: (_LAYER | _RENAMED)[m[1]], text)
    return GENERAL.renamed(text)


def said_back(tool: str, data: Any) -> Any:
    """What a tool underneath answered, with its advice in the names the model knows."""
    tool = bare(tool)
    if not isinstance(data, dict):
        return data
    if tool == "get_skill" and isinstance(data.get("text"), str):
        return data | {"text": in_guides(data["text"])} | ({"references": {k: in_guides(str(v)) for k, v in data["references"].items()}} if isinstance(data.get("references"), dict) else {})
    data = GENERAL.reworded(data, tool)
    if isinstance(data.get("next"), str):  # a note that refused a password says where it goes
        data = data | {"next": data["next"].replace("Use the vault tool, op=ask", "Use ask with kind=secret")}
    if tool == "connect" and data.get("fields") and data.get("status") == "needs_person":
        data = data | {"then": "If look about=keys has what fields asks for, call this again with fill, {field: \"vault:<id>\"}: Console puts the values in itself."}
    return data


def guide_name(folder: str) -> str:
    """The name a guide goes by here: `welcome` is set-up."""
    return next((name for name, kept in GUIDES.items() if kept == folder), folder)
