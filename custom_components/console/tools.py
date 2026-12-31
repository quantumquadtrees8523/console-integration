"""Console's own tools for AI agents, beside Sunrise's: one LLM API ("console").

`settings` changes Console itself (preferences.py) and `connect` starts a sign-in to something new (connect.py).

`dashboard` makes, changes and removes dashboards. Home Assistant has no action for that, so without this
tool an agent can't do "add a dashboard for the kids' room". op=create builds one the same way the Home
dashboard is (dashboard.py); op=get/check/save let the agent write the whole config itself, every save undoable.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import probatio as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm

from . import app, browse, connect, dashboard, kept, music, preferences, search, toolbox, vault, wording
from . import screens  # a screen in the chat (owner, 2026-12-30)
from .const import DOMAIN, NAME, PATH_CHAT
from .state import CHAT, PATH
from .stop import Stop, Stopped
from .trail import Trail

API_ID = DOMAIN

PROMPT = (
    "Each tool's description says how to use it. `music` runs anything about music and speakers: for \"play X by Y in the "
    "kitchen at 60\" call it once with op=play, what, artist, room and volume; search first only when the name is "
    "unclear. `more_tools` brings the tools you don't see: call it before saying you can't do something. Call `about` "
    "before answering a question about Console itself."
)


def music_players(hass: HomeAssistant) -> list[dict[str, Any]]:
    return music.players(hass)


class MusicTool(llm.Tool):
    integration = DOMAIN
    name = "music"
    title = "Music and speakers"
    description = (
        "Search, browse and play music through Music Assistant (Spotify and the household's other music "
        "services), and control the speakers. op=speakers lists them. op=search needs query (optional artist, "
        "kind). op=library lists the household's own playlists, albums, artists or tracks (kind; optional "
        "query, favorites). op=play needs what (a name or a uri) and room; optional artist, album, kind, "
        "volume 0-100, mode (play, replace, next, add) and radio=true for more like it. op=queue needs room. "
        "op=move needs room and to. op=control needs room and action (pause, resume, stop, next, previous, "
        "shuffle_on, shuffle_off, repeat_off, repeat_all, repeat_one, mute, unmute, volume with volume, seek "
        "with seconds). Play and move answer CHECKED when the speaker is really playing."
    )
    parameters = vol.Schema(
        {
            vol.Required("op", description="speakers, search, library, play, queue, move or control"): vol.In(
                ["speakers", "search", "library", "play", "queue", "move", "control"]
            ),
            vol.Optional("query", description="what to search for"): str,
            vol.Optional("what", description="what to play: a name, or a uri from search or library"): str,
            vol.Optional("artist"): str,
            vol.Optional("album"): str,
            vol.Optional("kind", description="track, album, artist, playlist, radio, podcast or audiobook"): str,
            vol.Optional("room", description="the speaker, by its room or name"): str,
            vol.Optional("to", description="the speaker to move the music to"): str,
            vol.Optional("volume", description="0 to 100"): vol.Coerce(int),
            vol.Optional("mode", description="play, replace, next or add"): str,
            vol.Optional("radio", description="keep playing similar music afterwards"): bool,
            vol.Optional("favorites", description="only favorites, for op=library"): bool,
            vol.Optional("action", description="for op=control"): str,
            vol.Optional("seconds", description="for action=seek"): vol.Coerce(int),
        }
    )
    annotations = llm.ToolAnnotations(read_only=False, destructive=False, idempotent=False, open_world=True)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        try:
            held = await kept.holds(hass, llm_context.context.user_id if llm_context.context else None)
            return llm.ToolResult(data=await music.run(hass, dict(tool_input.tool_args or {}), held), error=False)
        except music.Refused as error:
            return llm.ToolResult(data={"error": str(error)}, error=False)


class AboutTool(llm.Tool):
    integration = DOMAIN
    name = "about"
    title = "About Console"
    description = (
        "Console's own facts, read live: versions, the plan and this month's credits, the two off switches, "
        "support mode, the relay's address, how the box is doing (memory, disk, processor, temperature), which tools and music services this house has, and what this "
        "chat can't do. Call it before answering anything about Console itself."
    )
    parameters = vol.Schema({})
    annotations = llm.ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        from . import about  # noqa: PLC0415

        return llm.ToolResult(data=await about.facts(hass, llm_context.context.user_id if llm_context.context else None), error=False)


class DashboardTool(llm.Tool):
    integration = DOMAIN
    name = "dashboard"
    title = "Make, change or remove a dashboard"
    description = (
        "Home Assistant dashboards. op=list: every dashboard (title, url, mode). Quick layout: op=create needs a "
        "title and rooms and/or entity_ids and builds tiles for the things exposed to Assist; op=remove takes a "
        "title Console made. Anything richer (map, history-graph, statistics-graph, gauge, conditional, stacks, "
        "markdown, sections, badges, installed custom: cards): op=get reads a dashboard's full Lovelace config by "
        "url or title; op=check is the dry run of a config, saving nothing; op=save writes a whole config to the "
        "dashboard at url, or to a new one named title, and returns change_id; op=undo with change_id puts back "
        "what that save replaced. Get before you change an existing one, then save the whole edited config. "
        "Use only entity ids that exist (from house_map); a map needs things with a location (person.*, "
        "device_tracker.*, zone.*)."
    )
    parameters = vol.Schema(
        {
            vol.Required("op", description="list, create, remove, get, check, save or undo"): vol.In(
                ["create", "list", "remove", "get", "check", "save", "undo"]
            ),
            vol.Optional("title", description="the dashboard's name, e.g. Kids' room"): str,
            vol.Optional("url", description="an existing dashboard's address, e.g. /console-home or /lovelace"): str,
            vol.Optional("rooms", description="room names whose things go on it, for op=create"): [str],
            vol.Optional("entity_ids", description="extra things to show, by entity id, for op=create"): [str],
            vol.Optional("config", description="the whole Lovelace config, {views: [...]}, for check and save"): dict,
            vol.Optional("change_id", description="from op=save, for op=undo"): str,
        }
    )
    annotations = llm.ToolAnnotations(read_only=False, destructive=True, idempotent=False, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        args = dict(tool_input.tool_args or {})
        data = hass.data[DOMAIN]
        op = args.get("op")
        if op != "list" and not await _admin(hass, llm_context):
            return llm.ToolResult(data={"error": "Only a Home Assistant administrator's agent can read or change dashboards."}, error=False)
        title, url = str(args.get("title") or ""), str(args.get("url") or "")
        try:
            if op == "list":
                result: dict[str, Any] = {"dashboards": dashboard.all_dashboards(hass, data)}
            elif op == "create":
                result = await dashboard.make(hass, data, title, list(args.get("rooms") or []), list(args.get("entity_ids") or []))
            elif op == "remove":
                result = await dashboard.unmake(hass, data, title)
            elif op == "get":
                result = await dashboard.get(hass, data, url, title)
            elif op == "check":
                result = dashboard.check(hass, args.get("config"))
            elif op == "save":
                result = await dashboard.save(hass, data, url, title, args.get("config"))
            else:
                result = await dashboard.undo(hass, data, str(args.get("change_id") or ""))
        except dashboard.Refused as error:
            result = {"error": str(error)}
        return llm.ToolResult(data=result, error=False)


class SettingsTool(llm.Tool):
    """Console changing itself because someone asked it to."""

    integration = DOMAIN
    name = "settings"
    title = "Change Console itself"
    description = (
        "Console's own settings, changed by asking. op=list shows each one: its value, its choices and what they "
        "mean. op=set needs setting and value. thinking is usual, more or most (\"think harder\" is one step up, "
        "\"as hard as you can\" is most). quiet_hours is like 22:00-07:00, or off. acting is low, high or full: what "
        "Console does on websites without a yes. Less works here; more takes the person's own tap in Console settings. stronger_model, "
        "suggested_routines, reply_style and chat_suggestions are on or off. The answer has the value it had "
        "before: say what changed, and that they can ask for it back. The off switches, the chat's own switch and "
        "support mode aren't here: a person changes those in Console settings."
    )
    parameters = vol.Schema(
        {
            vol.Required("op", description="list or set"): vol.In(["list", "set"]),
            vol.Optional("setting", description="for op=set: " + ", ".join(wording.SETTINGS)): str,
            vol.Optional("value", description="for op=set: the new value"): str,
        }
    )
    annotations = llm.ToolAnnotations(read_only=False, destructive=False, idempotent=True, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        args = dict(tool_input.tool_args or {})
        data = hass.data[DOMAIN]
        if args["op"] == "list":
            return llm.ToolResult(data={"settings": preferences.listing(data)}, error=False)
        if not await _admin(hass, llm_context):
            return llm.ToolResult(data={"error": wording.SETTINGS_ADMIN}, error=False)
        try:
            done = preferences.change(data, str(args.get("setting") or ""), str(args.get("value") or ""))
        except preferences.Refused as error:
            return llm.ToolResult(data={"error": str(error)}, error=False)
        words = wording.SETTINGS[done.setting]
        meaning = words["choices"].get(done.now) if isinstance(words["choices"], dict) else words["about"]
        return llm.ToolResult(data={"ok": True, "setting": done.setting, "was": done.was, "now": done.now, "means": meaning}, error=False)


class ConnectTool(llm.Tool):
    """The sign-in link for something new, in the chat and on the asker's phone."""

    integration = DOMAIN
    name = "connect"
    title = "Connect a service or a phone"
    description = (
        "Set something up in the house: a service, an account, a brand of device, or the person's own phone (\"connect "
        "Ring\", \"add my Hue lights\", \"connect my iPhone\"). what is its name as they said it. This does the setup itself, "
        "as far as it can. status=done: say what it brought. status=needs_person: say in one sentence what is needed "
        "(needs); Console shows it under your reply (the question itself, or a button also sent to the phones in sent_to), so never write a "
        "link yourself. ok=false says why in words: pass that on, with the closest names if there are some. "
        "needs_key means the maker wants a key first: say so. status=ask_first: Console "
        "asks them itself, so add nothing. Say what_it_gives "
        "when it's there. Never ask for a password, code or key in words. When needs_person comes with fields (what "
        "the page wants typed) and the house's keys hold it (the vault tool), call this again with the same what and "
        "fill={field: \"vault:<id>\"}: Console puts the values in itself, and you never see them."
    )
    parameters = vol.Schema(
        {
            vol.Required("what", description="what to connect, by name"): str,
            vol.Optional("fill", description="fields of the setup's page answered from the house's keys: {field: \"vault:<id>\"}. Only vault references, never a value"): {str: str},
        }
    )
    annotations = llm.ToolAnnotations(read_only=False, destructive=False, idempotent=True, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        if not await _admin(hass, llm_context):
            return llm.ToolResult(data={"error": wording.SETTINGS_ADMIN}, error=False)
        user_id = llm_context.context.user_id if llm_context.context else None
        args = dict(tool_input.tool_args or {})
        fill = args.get("fill") if isinstance(args.get("fill"), dict) and llm_context.platform == DOMAIN else None
        if fill and not all(vault.ref(value) for value in fill.values()):  # a model never writes a key itself
            return llm.ToolResult(data={"ok": False, "why": "fill takes only vault:<id> references. A key or password never goes through you: use the vault tool."}, error=False)
        return llm.ToolResult(data=await connect.start(hass, str(args.get("what") or ""), user_id, fill=fill), error=False)


class BrowseTool(llm.Tool):
    """Using a website, in a web browser rented for it (browse.py). Only Console's own chat has this one."""

    integration = DOMAIN
    name = "browse"
    title = "Use a website"
    description = (
        "Use a website for the person in a real web browser: check an order or a booking, fill in a form, get something "
        "done in an account. Not for research: to look something up, use search first, and this only for what a page shows "
        "after a sign-in or a form, or when search can't be used. An agent of its own does it "
        "and knows nothing but `task`, so put everything it needs there in one "
        "to four sentences: what to find out or do, on which website if they said, and the details they gave you. Leave out "
        "anything about the house or its people that the website doesn't need, and never put a password, code or card number "
        "in it. It signs in by itself with a login the house's keys hold for that website, and can make a key or token in an "
        "account the house has and keep it in the house's keys without reading it (say so in task). It asks the person itself "
        "where this house wants to be asked, and before a new account, terms or money. Your turn ends with its "
        "answer, so do the rest of the request first; only when it kept something do you go on, with kept (vault:<id>) and "
        "nothing the website said. If a browser is already waiting for them, this goes on in it. "
        "op=erase_sign_ins forgets the websites Console is signed in to for this person. Not for the house, its devices or "
        "the router, and not for connecting a service to the house (connect)."
    )
    parameters = vol.Schema(
        {
            vol.Required("op", description="use or erase_sign_ins"): vol.In(["use", "erase_sign_ins"]),
            vol.Optional("task", description="for op=use: the whole job, for someone who has seen nothing of this chat"): str,
        }
    )
    annotations = llm.ToolAnnotations(read_only=False, destructive=True, idempotent=False, open_world=True)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        args, context = dict(tool_input.tool_args or {}), llm_context.context
        data = hass.data[DOMAIN]
        user_id = context.user_id if context else None
        if args["op"] == "erase_sign_ins":
            if not data.browsers.remembers(user_id):
                return llm.ToolResult(data={"ok": True, "says": wording.BROWSER_NOTHING_SAVED}, error=False)
            gone = await data.browsers.forget(user_id)
            return llm.ToolResult(data={"ok": gone, "says": wording.BROWSER_FORGOTTEN if gone else wording.BROWSER_NOT_FORGOTTEN}, error=False)
        return await _use(data, "browsers", str(args.get("task") or ""), llm_context)


class PhoneTool(llm.Tool):
    """Using a maker's app, on the house's own phone (phone.py). Only Console's own chat has this one, in a house with a phone."""

    integration = DOMAIN
    name = "phone"
    title = "Use an app"
    description = (
        "Use a maker's app for the person, on an Android phone that belongs to the house: get an app from the store, sign in "
        "with what the house keeps for it, and do or look up something in it. For smart-home apps (lights, plugs, locks, "
        "heating, cameras, vacuums), when this house's own tools can't do it: try those first. For research use search, and for "
        "what a website can do use browse; another kind of app only when the person asks for that app. An agent of its own does it and "
        "knows nothing but `task`, so put everything it needs there in one to four sentences: which app or maker, what to do "
        "or find out, and the details they gave you, with the names the app itself would use. Leave out anything about the "
        "house or its people that the app doesn't need, and never put a password or code in it. The person sees the phone in "
        "the chat and does a first sign-in on it themselves. It asks them itself where this house wants to be asked, and always "
        "before a new account, terms, money, locks, garage doors, alarms and heat. Your turn ends with its answer, so do the "
        "rest of the request first. If the phone is already waiting for them, this goes on with it."
    )
    parameters = vol.Schema({vol.Required("task", description="the whole job, for someone who has seen nothing of this chat"): str})
    annotations = llm.ToolAnnotations(read_only=False, destructive=True, idempotent=False, open_world=True)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        return await _use(hass.data[DOMAIN], "phones", str(tool_input.tool_args.get("task") or ""), llm_context)


async def _use(data, which: str, task: str, llm_context: llm.LLMContext) -> llm.ToolResult:
    """Hand a job to the agent of a website or of an app, and bring back what it says."""
    from .conversation import TRAIL  # noqa: PLC0415 (it imports this file)

    context, task = llm_context.context, task.strip()[:2000]
    if not task:
        return llm.ToolResult(data={"error": "Say what to do in task."}, error=False)
    try:
        came = await getattr(data, which).start(context.user_id if context else None, CHAT.get() or "", task, data.stops.get(context.id) or Stop(), TRAIL.get() or Trail(None))
    except Stopped:
        return llm.ToolResult(data={"ok": False, "closed": f"the person pressed Stop, and the {'browser is closed' if which == 'browsers' else 'phone is put down'}"}, error=False)
    return llm.ToolResult(data={"how": came.how, "say": came.words, "choices": came.choices, "view": came.view, "cost_usd": came.cost_usd, "kept": came.kept}, error=False)


class MoreTools(llm.Tool):
    """The rest of the tools, by kind. The agent's loop (conversation.py) offers them from its next call."""

    integration = DOMAIN
    name = toolbox.MORE
    title = "Get more tools"
    description = (
        "You see only the tools most requests need. This brings more, ready for your next step. kind is one of: routines "
        "(automations, schedules, what changed, undo, checkpoints), devices (diagnose, fix, network, find and add new "
        "ones, names and rooms), dashboards, console (its settings, facts, usage, speed, updates, this person's "
        "earlier chats), notes_and_skills (remember and forget things, step-by-step skills), rules (what only "
        "administrators may do here), search (look something up on the web: first, for any research), websites (then, to get "
        "something done on one: fill in forms, do something in an account), keys (the house's keys and passwords: keep, use and replace them)."
    )
    kinds = [kind for kind in toolbox.GROUPS if kind != "apps"]
    parameters = vol.Schema({vol.Required("kind", description="which kind of tools"): vol.In(kinds)})
    annotations = llm.ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        kind = tool_input.tool_args["kind"]
        if kind == "apps":
            user_id = llm_context.context.user_id if llm_context.context else None
            why = await hass.data[DOMAIN].phones.why_not(user_id) if PATH.get() == PATH_CHAT else wording.PHONE_CHAT_ONLY
            if why:
                return llm.ToolResult(data={"ready": [], "why": why}, error=False)
        if kind == "websites":
            user_id = llm_context.context.user_id if llm_context.context else None
            why = await hass.data[DOMAIN].browsers.why_not(user_id) if PATH.get() == PATH_CHAT else wording.BROWSER_CHAT_ONLY
            if why:
                return llm.ToolResult(data={"ready": [], "why": why}, error=False)
        if kind == "search" and (why := await hass.data[DOMAIN].search.why_not(llm_context.context.user_id if llm_context.context else None)):
            return llm.ToolResult(data={"ready": [], "why": why}, error=False)
        if kind == "keys" and not await _admin(hass, llm_context):
            return llm.ToolResult(data={"ready": [], "why": wording.VAULT_ADMINS}, error=False)
        return llm.ToolResult(data={"ready": list(toolbox.GROUPS[kind])}, error=False)


class MoreToolsWithApps(MoreTools):
    """The same, in a house that has a phone for makers' apps."""

    description = MoreTools.description.removesuffix(".") + ", apps (a smart-home maker's app, on the house's own phone, for what the other tools can't do)."
    parameters = vol.Schema({vol.Required("kind", description="which kind of tools"): vol.In(list(toolbox.GROUPS))})


HISTORY_MAX = 200


class ChatHistoryTool(llm.Tool):
    """The asking person's own chat with Console, read-only. The same messages the chat card already
    gives the model as earlier context; never another person's, and nothing for a turn with no one
    signed in (a pipeline, an automation)."""

    integration = DOMAIN
    name = "chat_history"
    title = "Read my chat with Console"
    description = (
        "The signed-in person's own earlier messages in Console's chat and Console's replies, oldest first: "
        "each with when, who (you or console) and the text. Only theirs, never another household member's. "
        "limit is how many of the newest messages (at most 200); days keeps only the last N days."
    )
    parameters = vol.Schema(
        {
            vol.Optional("limit", description="how many of the newest messages, at most 200"): vol.Coerce(int),
            vol.Optional("days", description="only messages from the last N days"): vol.Coerce(int),
        }
    )
    annotations = llm.ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        args = dict(tool_input.tool_args or {})
        user_id = llm_context.context.user_id if llm_context.context else None
        if not user_id:
            return llm.ToolResult(data={"error": "Only a signed-in person's own chat can be read, and nobody is signed in to this turn."}, error=False)
        limit = max(1, min(int(args.get("limit") or HISTORY_MAX), HISTORY_MAX))
        messages = hass.data[DOMAIN].history.last(user_id, limit)
        if args.get("days"):
            since = datetime.now(UTC) - timedelta(days=max(1, int(args["days"])))
            messages = [m for m in messages if _when(m.get("at")) >= since]
        out = [{"at": m.get("at"), "who": m.get("who"), "text": browse.as_read(m)} for m in messages]
        return llm.ToolResult(
            data={"messages": out, "count": len(out), "yours": sum(1 for m in out if m["who"] == "you")}, error=False
        )


# --- a screen in the chat (screens.py; owner, 2026-12-30), one block ----------------------------------


class ScreenTool(llm.Tool):
    """Which screen to put under the reply. Console builds it; the agent never writes a field or reads what's typed."""

    integration = DOMAIN
    name = "screen"
    title = "Show a settings screen"
    description = (
        "Put a screen under your reply for something the person changes or types themselves. Console builds the screen; "
        "you only say which one, by name. show=device: one device's own settings (its name, its room, whether it's on the "
        "House screens, each thing it has, removing it): name is the device as they call it, room its room when two "
        "share a name; never an id. show=options: what something connected here lets them change (name is the service "
        "or brand; change=settings, or sign_in when its sign-in stopped working, or connection when it moved to a new "
        "address). show=secret: one box for a password or key the house needs (name says what it's for, like \"Spotify "
        "password\"; kind=password or key; site and username if you know them). It goes from their hands to the "
        "house's keys and never to you, so never ask for one in the chat. show=app: an app's own settings (name is the "
        "app). ok=true: the screen is under your reply; say so in one short sentence and stop. Never list what's on it. "
        "ok=false says why in words: pass that on."
    )
    parameters = vol.Schema(
        {
            vol.Required("show", description="device, options, secret or app"): str,
            vol.Required("name", description="the device, the service, what the secret is for, or the app, by name"): str,
            vol.Optional("room", description="device: its room, when two share a name"): str,
            vol.Optional("change", description="options: settings, sign_in or connection"): str,
            vol.Optional("kind", description="secret: password or key"): str,
            vol.Optional("site", description="secret: the website or service it's for"): str,
            vol.Optional("username", description="secret: the account name it goes with, if known"): str,
            vol.Optional("page", description="app: which of its screens, when it has several"): str,
        }
    )
    annotations = llm.ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        if not await _admin(hass, llm_context):
            return llm.ToolResult(data={"ok": False, "why": wording.SCREEN_ADMIN}, error=False)
        return llm.ToolResult(data=await screens.pick(hass, dict(tool_input.tool_args or {})), error=False)


# --- end of the block ----------------------------------------------------------------------------------


def _when(at: Any) -> datetime:
    try:
        when = datetime.fromisoformat(str(at))
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)
    return when if when.tzinfo else when.replace(tzinfo=UTC)


async def _admin(hass: HomeAssistant, llm_context: llm.LLMContext) -> bool:
    """A signed-in person must be an administrator; Home Assistant's own pipelines (no user) may not
    change dashboards at all."""
    user_id = llm_context.context.user_id if llm_context.context else None
    user = await hass.auth.async_get_user(user_id) if user_id else None
    return bool(user and user.is_admin)


class ConsoleAPI(llm.API):
    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass=hass, id=API_ID, name=NAME)

    async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
        tools: list[llm.Tool] = [MusicTool(), DashboardTool(), AboutTool(), ChatHistoryTool(), SettingsTool(), ConnectTool(), MoreToolsWithApps() if self.hass.data[DOMAIN].data.get("phone") else MoreTools()]
        # A web browser needs a person with a screen in front of them, so it's for Console's own chat, and no other agent.
        user_id = llm_context.context.user_id if llm_context.context else None
        if llm_context.platform == DOMAIN and PATH.get() == PATH_CHAT and await self.hass.data[DOMAIN].browsers.why_not(user_id) is None:
            tools.append(BrowseTool())
        if llm_context.platform == DOMAIN and PATH.get() == PATH_CHAT and await self.hass.data[DOMAIN].phones.why_not(user_id) is None:
            tools.append(PhoneTool())
        # What an app can do beyond the generic (app.py): where an adapter in use names anything, or one can be asked for.
        if self.hass.data[DOMAIN].apps.offered_now():
            tools.append(app.AppTool())
        if llm_context.platform == DOMAIN and PATH.get() == PATH_CHAT:  # a screen needs the chat to be shown in (owner, 2026-12-30)
            tools.append(ScreenTool())
        # The house's keys and web search (vault.py, search.py): owner, 2026-12-30. For Console's own agent only: it's the
        # one whose loop takes the house's tools away once it has read from outside (conversation.py).
        if llm_context.platform == DOMAIN:
            if await _admin(self.hass, llm_context):
                tools.append(vault.VaultTool())
            if await self.hass.data[DOMAIN].search.why_not(user_id) is None:
                tools.append(search.SearchTool())
        return llm.APIInstance(api=self, api_prompt=PROMPT, llm_context=llm_context, tools=tools)
