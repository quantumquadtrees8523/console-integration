"""What the chat card and Console settings ask over Home Assistant's WebSocket.

Reading is for anyone signed in to Home Assistant. Changing or deleting anything is for administrators.
"""

from __future__ import annotations

import logging
from typing import Any

import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from . import backups, dashboard, devices, features, harness, knows, metrics, offers, overlap, preferences, suggestions, voice, wipe, wording
from .browse import Browsers
from .const import DOMAIN, PATH_CHAT, ROUTE_LOCAL
from .history import new_id
from .state import TurnedOff
from .status import status
from .stop import BACK_S, Stopped
from .trail import LiveTurn

EARLIER = 20  # messages of a thread given to a model that starts fresh on it (after a restart, or a long pause)

_LOGGER = logging.getLogger(__name__)


@callback
def async_setup(hass: HomeAssistant) -> None:
    for command in (
        ws_status,
        ws_onboarding_offered,
        ws_onboarding_hold,
        ws_knows,
        ws_profile,
        ws_profile_end,
        ws_memory_read,
        ws_memory_write,
        ws_memory_delete,
        ws_learned_forget,
        ws_assist_clear,
        ws_dashboard_rebuild,
        ws_support_set,
        ws_wipe,
        ws_relink,
        ws_backup_status,
        ws_backup_now,
        ws_chat,
        ws_chat_watch,
        ws_chat_cancel,
        ws_tasks,
        ws_tasks_stop,
        ws_picker,
        ws_chat_threads,
        ws_chat_history,
        ws_chat_thread_delete,
        ws_chat_clear,
        ws_suggestions,
        ws_suggestions_set,
        ws_suggestions_run,
        ws_suggestions_seen,
        ws_suggestion_tap,
        ws_suggestion_keep,
        ws_today_press,
        ws_suggestion_dismiss,
        ws_features,
        ws_features_set,
        ws_settings_set,
        ws_usage_paths,
        ws_box,
        ws_metrics,
        ws_metrics_set,
        ws_metrics_seen,
        ws_update_now,
        ws_update_answer,
        ws_chat_feed,
        ws_browser_view,
        ws_browser_drive,
        ws_browser_stop,
        ws_browser_forget,
    ):
        websocket_api.async_register_command(hass, command)


@websocket_api.websocket_command({vol.Required("type"): "console/status"})
@websocket_api.async_response
async def ws_status(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    data = hass.data[DOMAIN]
    answer = status(hass, data) | {"is_admin": connection.user.is_admin}
    answer["onboarding"] = await knows.onboarding(hass, data, connection.user)
    # Console's own look (owner, 2026-12-30): what it's built on, and for someone who manages the house the way to its screens.
    answer["about"] = {"credit": wording.CREDIT, "advanced": wording.ADVANCED if connection.user.is_admin else None}
    connection.send_result(msg["id"], answer)


@websocket_api.websocket_command({vol.Required("type"): "console/box"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_box(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """How the box is doing: memory, disk, processor, temperature. Only for looking."""
    connection.send_result(msg["id"], await hass.data[DOMAIN].box.report())


@websocket_api.websocket_command({vol.Required("type"): "console/onboarding/offered"})
@callback
def ws_onboarding_offered(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The chat card has offered the welcome once: it won't open with the offer again."""
    data = hass.data[DOMAIN]
    data.data["onboarding"]["offered"] = True
    data.changed()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "console/onboarding/hold", vol.Optional("take_over"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_onboarding_hold(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Start the welcome, go on with it, or take it over: one person sets the house up at a time (knows.py)."""
    connection.send_result(msg["id"], await knows.hold_onboarding(hass, hass.data[DOMAIN], connection.user, bool(msg.get("take_over"))))


@websocket_api.websocket_command({vol.Required("type"): "console/knows"})
@websocket_api.async_response
async def ws_knows(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What the house knows about the people in it."""
    answer = await knows.everything(hass, hass.data[DOMAIN])
    if hass.data[DOMAIN].logins.is_guest(connection.user.id):
        answer["memory"] = []  # the household's notes aren't a guest's to read, here or by asking
    connection.send_result(msg["id"], answer)


@websocket_api.websocket_command({vol.Required("type"): "console/profile"})
@websocket_api.async_response
async def ws_profile(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The signed-in person's own page: who they are here, what they're signed in on, and what is kept of theirs."""
    data, user = hass.data[DOMAIN], connection.user
    role = "owner" if user.is_owner else "admin" if user.is_admin else "guest" if data.logins.is_guest(user.id) else "member"
    made = await data.logins.made_here(user.id)
    has_password = any(one.auth_provider_type == "homeassistant" for one in user.credentials)
    connection.send_result(msg["id"], {
        "name": user.name or "",
        "role": role,
        "words": wording.PROFILE_ROLES[role],
        "password": "none" if made else "yes" if has_password else "elsewhere",
        "site": data.data.get("site"),
        "devices": devices.mine(hass, user, connection.refresh_token_id, data.data.get("site"), data.data.get("site_sign_in")),
        "voice": {"made": data.voices.made(user.id), "available": await data.voices.available()},
        "chat_messages": data.history.count(user.id),
        "chats_kept": wording.CHATS_SHARED if harness.shares(data) else wording.CHATS_KEPT,
        "website_sign_ins": data.browsers.remembers(user.id),
    })


@websocket_api.websocket_command({vol.Required("type"): "console/profile/end", vol.Required("device"): str})
@websocket_api.async_response
async def ws_profile_end(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Sign out one of the person's own devices."""
    data = hass.data[DOMAIN]
    if await devices.end_mine(hass, connection.user, msg["device"], connection.refresh_token_id, data.data.get("site"), data.data.get("site_sign_in")):
        connection.send_result(msg["id"], {"ok": True})
    else:
        connection.send_error(msg["id"], "not_found", wording.PROFILE_NO_DEVICE)


@websocket_api.websocket_command({vol.Required("type"): "console/memory/read", vol.Required("name"): str})
@websocket_api.async_response
async def ws_memory_read(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    guest = hass.data[DOMAIN].logins.is_guest(connection.user.id)
    text = None if guest else await knows.memory_read(hass, msg["name"])
    if text is None:
        connection.send_error(msg["id"], "not_found", "There's no memory file with that name.")
        return
    connection.send_result(msg["id"], {"name": msg["name"], "text": text})


@websocket_api.websocket_command(
    {vol.Required("type"): "console/memory/write", vol.Required("name"): str, vol.Required("text"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_memory_write(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        await knows.memory_write(hass, msg["name"], msg["text"])
    except Exception as error:  # noqa: BLE001 (Sunrise's own refusals are worded for the person)
        connection.send_error(msg["id"], "refused", str(error))
        return
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "console/memory/delete", vol.Required("name"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_memory_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        await knows.memory_delete(hass, msg["name"])
    except Exception as error:  # noqa: BLE001
        connection.send_error(msg["id"], "refused", str(error))
        return
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "console/learned/forget", vol.Required("sentence_id"): str})
@websocket_api.require_admin
@callback
def ws_learned_forget(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], {"ok": hass.data[DOMAIN].learned.forget(msg["sentence_id"])})


@websocket_api.websocket_command({vol.Required("type"): "console/assist/clear"})
@websocket_api.require_admin
@callback
def ws_assist_clear(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], {"cleared": knows.clear_assist_runs(hass)})


@websocket_api.websocket_command({vol.Required("type"): "console/dashboard/rebuild"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_dashboard_rebuild(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    connection.send_result(msg["id"], await dashboard.ensure(hass, hass.data[DOMAIN], force=True))


@websocket_api.websocket_command({vol.Required("type"): "console/support/set", vol.Required("on"): bool})
@websocket_api.require_admin
@callback
def ws_support_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    who = connection.user.name or "an administrator"
    connection.send_result(msg["id"], hass.data[DOMAIN].support.set(msg["on"], who))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "console/wipe",
        vol.Required("level"): vol.In(["data", "factory"]),
        vol.Required("confirm"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_wipe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Erase Console and Sunrise data, or factory reset Home Assistant. The words must be typed."""
    try:
        if msg["level"] == "data":
            done = await wipe.erase_data(hass, msg["confirm"])
        else:
            done = await wipe.factory_reset(hass, msg["confirm"])
    except wipe.Refused as error:
        connection.send_error(msg["id"], "not_confirmed", str(error))
        return
    connection.send_result(msg["id"], done)


@websocket_api.websocket_command({vol.Required("type"): "console/relink"})
@websocket_api.require_admin
@callback
def ws_relink(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Let the relay hand this house a key again after its data was erased."""
    data = hass.data[DOMAIN]
    data.data["unlinked"] = False
    data.changed()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "console/backup/status"})
@callback
def ws_backup_status(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], backups.status(hass))


@websocket_api.websocket_command({vol.Required("type"): "console/backup/now"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_now(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        connection.send_result(msg["id"], await backups.backup_now(hass))
    except backups.Unavailable as error:
        connection.send_error(msg["id"], "unavailable", str(error))
    except Exception as error:  # noqa: BLE001 (Home Assistant's own reason, e.g. a backup already running)
        connection.send_error(msg["id"], "failed", str(error))


def _thread_for(data, user_id: str, asked: str | None) -> str:
    """The thread a message goes into: the one asked for when it is this person's own (or nobody's yet),
    else a new one. A thread's id is its conversation's id, so nobody can join another person's."""
    if asked and all(thread["id"] != asked for other, threads in data.history.people.items() if other != user_id for thread in threads):
        return asked
    return new_id()


@websocket_api.websocket_command(
    {
        vol.Required("type"): "console/chat",
        vol.Required("text"): str,
        vol.Optional("thread_id"): vol.Any(str, None),
        vol.Optional("overlap", default=False): bool,  # go beside what this chat is still being answered (overlap.py)
        vol.Optional("spoken", default=False): bool,  # on a voice call: the reply is read aloud (voice.py)
        vol.Optional("conversation_id"): vol.Any(str, None),  # what the card before threads sent
        vol.Optional("earlier", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=40)),  # the same; not used
    }
)
@websocket_api.async_response
async def ws_chat(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One turn with Console's agent in one of this person's chats, told as it happens. The answer to the
    command is the thread's id; then events follow (trail.py): steps, thinking, pieces of the reply, and at
    last `done` with the whole reply. What was said, and the steps behind the reply, go into that thread on
    the box. The turn carries on if the card goes away: a card that opens the thread meanwhile watches it
    (console/chat/watch), and one that opens it afterwards finds the reply there."""
    import time  # noqa: PLC0415

    from homeassistant.components import conversation  # noqa: PLC0415

    data = hass.data[DOMAIN]
    user_id = connection.user.id
    text = msg["text"].strip()
    thread_id = _thread_for(data, user_id, msg.get("thread_id") or msg.get("conversation_id"))

    def send(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    beside = data.live.get(thread_id) or []
    if beside and (not msg["overlap"] or len(beside) >= overlap.MOST):
        connection.send_error(msg["id"], "busy", wording.CHAT_BUSY)
        return
    live = LiveTurn(user_id)
    data.live.setdefault(thread_id, []).append(live)
    live.attach(send)
    connection.subscriptions[msg["id"]] = lambda: live.detach(send)
    connection.send_result(msg["id"], {"thread_id": thread_id, "conversation_id": thread_id})
    live.emit({"kind": "thread", "thread_id": thread_id, "turn": live.id})  # first, so a card knows which chat this is before anything else
    if not text:
        data.ended(thread_id, live)
        send({"kind": "done", "reply": "", "thread_id": thread_id, "conversation_id": thread_id, "error": True})
        return
    context = connection.context(msg)
    data.earlier[context.id] = data.history.context(user_id, thread_id, EARLIER)
    data.streams[context.id], data.stops[context.id] = live.emit, live.stop
    data.history.add(user_id, "you", text, thread_id)
    asked = data.history.newest_at(user_id, thread_id)
    started = time.monotonic()
    try:
        data.via[context.id] = PATH_CHAT
        result = await live.stop.race(conversation.async_converse(
            hass, text, thread_id, context, hass.config.language, agent_id="conversation.console",
            extra_system_prompt=voice.BRIEF if msg["spoken"] else None,
        ), grace=BACK_S)
        speech = (result.response.speech.get("plain") or {}).get("speech") or ""
        failed = result.response.response_type.value == "error"
    except Stopped:  # it was pressed, and the agent didn't end the request in time by itself
        live.stop.worked = True
        speech, failed = wording.stopped([], [], still=True), False
    except Exception as error:  # noqa: BLE001 (whatever went wrong, the card must hear the end of the turn)
        speech, failed = wording.MODEL_FAILED_REPLY, True
        _LOGGER.warning("Console: a chat turn failed (%s)", type(error).__name__)
    finally:
        for held in (data.streams, data.stops, data.earlier, data.via):
            held.pop(context.id, None)
        data.ended(thread_id, live)
    if not speech:
        speech, failed = wording.MODEL_FAILED_REPLY, True
    ms = round((time.monotonic() - started) * 1000)
    kept = live.kept
    data.history.add(
        user_id, "console", speech, thread_id, after=asked,
        failed=failed, steps=kept.steps, meta={k: kept.meta.get(k) for k in ("route", "cost_usd", "choices", "model", "browser", "website", "screen") if k in kept.meta} | {"ms": ms} | ({"first": kept.first} if kept.first else {}),
    )  # fmt: skip
    live.emit({"kind": "done", "reply": speech, "thread_id": thread_id, "conversation_id": thread_id, "error": failed, "ms": ms, "stopped": live.stop.worked})


@websocket_api.websocket_command({vol.Required("type"): "console/chat/cancel", vol.Required("thread_id"): str, vol.Optional("turn"): vol.Any(str, None)})
@callback
def ws_chat_cancel(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop, for the turn named, or every turn running in one of this person's chats (or anyone's, for an administrator). The answer says
    whether there was one; the turn's own `done` says what had already happened. Closing the card is never a Stop."""
    mine = [live for live in hass.data[DOMAIN].live.get(msg["thread_id"], []) if (live.user_id == connection.user.id or connection.user.is_admin) and msg.get("turn") in (None, live.id)]
    for live in mine:
        live.stop.press()
        live.emit({"kind": "stopping"})
    connection.send_result(msg["id"], {"stopping": bool(mine)})


@websocket_api.websocket_command({vol.Required("type"): "console/tasks"})
@callback
def ws_tasks(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Follow what agents are doing outside a chat (tasks.py): all of it now, and again at each change."""
    tasks = hass.data[DOMAIN].tasks
    last: list[Any] = [None]

    @callback
    def send() -> None:
        rows = tasks.view(connection.user.id, connection.user.is_admin)
        key = [(row["id"], row["stopping"]) for row in rows]
        if key != last[0]:
            last[0] = key
            connection.send_message(websocket_api.event_message(msg["id"], {"tasks": rows}))

    connection.subscriptions[msg["id"]] = tasks.listen(send)
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command({vol.Required("type"): "console/tasks/stop", vol.Exclusive("task_id", "which"): str, vol.Exclusive("kind", "which"): str})
@callback
def ws_tasks_stop(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop one of them, or all of one kind. People stop their own; an administrator, any."""
    done = hass.data[DOMAIN].tasks.stop(connection.user.id, connection.user.is_admin, msg.get("task_id"), msg.get("kind"))
    connection.send_result(msg["id"], {"stopping": done})


@websocket_api.websocket_command({vol.Required("type"): "console/chat/watch", vol.Required("thread_id"): str})
@callback
def ws_chat_watch(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Watch the turn running in one of this person's chats (the newest, when there are several): everything it has done so far, then the
    rest, ending with `done`. The answer says whether a turn is running at all; when none is, one `gone`
    event follows, so a card that was waiting reads the thread again instead."""
    live = hass.data[DOMAIN].live.get(msg["thread_id"], [None])[-1]

    def send(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    if live is None or live.user_id != connection.user.id:
        connection.send_result(msg["id"], {"working": False})
        send({"kind": "gone"})  # the turn ended a moment ago: the reply is in the thread
        return

    connection.subscriptions[msg["id"]] = lambda: live.detach(send)
    connection.send_result(msg["id"], {"working": True})
    live.attach(send)


@websocket_api.websocket_command({vol.Required("type"): "console/chat/threads"})
@callback
def ws_chat_threads(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """This person's chats, the one used last first."""
    data = hass.data[DOMAIN]
    rows = data.history.threads(connection.user.id)
    for row in rows:
        row["working"] = row["id"] in data.live
    connection.send_result(msg["id"], {"threads": rows})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "console/chat/history",
        vol.Optional("thread_id"): vol.Any(str, None),
        vol.Optional("before"): vol.Any(vol.Coerce(int), None),
        vol.Optional("limit", default=10): vol.All(vol.Coerce(int), vol.Range(min=1, max=50)),
    }
)
@callback
def ws_chat_history(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One of this person's chats, a page at a time, newest page first: what was said, and with each of
    Console's replies the steps behind it. With no thread named: the chat they used last. `working` says a
    turn is running in it right now (watch it with console/chat/watch)."""
    data = hass.data[DOMAIN]
    page = data.history.page(connection.user.id, msg.get("thread_id"), msg.get("before"), msg["limit"])
    live = data.live.get(page["thread_id"])
    connection.send_result(msg["id"], page | {"working": bool(live and live[-1].user_id == connection.user.id)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "console/chat/feed",
        vol.Optional("before"): vol.Any(vol.Coerce(int), None),
        vol.Optional("limit", default=10): vol.All(vol.Coerce(int), vol.Range(min=1, max=50)),
    }
)
@callback
def ws_chat_feed(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """This person's feed: their chats in the order they were started, a page at a time from the newest,
    each with its opening (what was asked and the reply) and how many replies follow. A chat's replies are
    read with console/chat/history; `working` says a turn is running in it right now."""
    data = hass.data[DOMAIN]
    feed = data.history.feed(connection.user.id, msg.get("before"), msg["limit"])
    for chat in feed["chats"]:
        live = data.live.get(chat["id"])
        chat["working"] = bool(live and live[-1].user_id == connection.user.id)
    connection.send_result(msg["id"], feed)


@websocket_api.websocket_command({vol.Required("type"): "console/chat/thread/delete", vol.Required("thread_id"): str})
@callback
def ws_chat_thread_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete one of this person's chats from the box."""
    hass.data[DOMAIN].overlaps.forget(msg["thread_id"])
    connection.send_result(msg["id"], {"deleted": hass.data[DOMAIN].history.delete(connection.user.id, msg["thread_id"])})


@websocket_api.websocket_command({vol.Required("type"): "console/chat/clear"})
@callback
def ws_chat_clear(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete all of this person's chats from the box."""
    hass.data[DOMAIN].overlaps.forget()
    connection.send_result(msg["id"], {"deleted": hass.data[DOMAIN].history.clear(connection.user.id)})


# --- suggestions and quick actions (suggestions.py) -------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): "console/suggestions", vol.Optional("today"): bool})
@websocket_api.async_response
async def ws_suggestions(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What the chat offers right now (`suggested`, always three, and `quick`), and for the settings
    page the suggested routines, the weekly run's setting and its last run. With `today`, also what the main
    screen puts forward: the cards and the day's tip (today.py)."""
    data = hass.data[DOMAIN]
    routines = data.cloud_state() not in ("operator_off", "ai_off", "cloud_off")  # the tools behind a suggested routine are off
    answer = await data.suggestions.listing(admin=connection.user.is_admin, routines=routines, user_id=connection.user.id)
    if not data.feature(features.CHIPS):
        answer["suggested"], answer["quick"] = [], []
    elif msg.get("today"):
        answer |= await data.today.listing(admin=connection.user.is_admin, agent=data.cloud_state() in ("ok", "near_limit"), user_id=connection.user.id)
    connection.send_result(
        msg["id"],
        answer | {"cost_note": wording.SUGGESTIONS_COST, "is_admin": connection.user.is_admin, "shown": data.feature(features.CHIPS)},
    )


@websocket_api.websocket_command({vol.Required("type"): "console/suggestions/set", vol.Required("on"): bool})
@websocket_api.require_admin
@callback
def ws_suggestions_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        connection.send_result(msg["id"], hass.data[DOMAIN].suggestions.set_on(msg["on"]))
    except TurnedOff as error:
        connection.send_error(msg["id"], "refused", str(error))


@websocket_api.websocket_command({vol.Required("type"): "console/suggestions/run"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_suggestions_run(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Run the weekly suggestions now (an administrator asked, so it runs even with the setting off)."""
    try:
        connection.send_result(msg["id"], await hass.data[DOMAIN].suggestions.run(force=True))
    except suggestions.Refused as error:
        connection.send_error(msg["id"], "refused", str(error))


@websocket_api.websocket_command({vol.Required("type"): "console/suggestions/seen", vol.Required("ids"): [str]})
@websocket_api.async_response
async def ws_suggestions_seen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The chat showed these suggestions to someone. One seen a few times and never tapped is discarded."""
    connection.send_result(msg["id"], await hass.data[DOMAIN].suggestions.seen(msg["ids"][:12]))


@websocket_api.websocket_command(
    {vol.Required("type"): "console/suggestions/tap", vol.Required("suggestion_id"): str, vol.Optional("thread_id"): vol.Any(str, None)}
)
@websocket_api.async_response
async def ws_suggestion_tap(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Run a suggestion or a quick action once, as the person who tapped it, and put it in their chat.
    Something to ask comes back as words (`ask`) for the card to send like any message."""
    data = hass.data[DOMAIN]
    user_id = connection.user.id
    try:
        done = await data.suggestions.tap(msg["suggestion_id"], user_id)
    except suggestions.Refused as error:
        metrics.tap(data, metrics.suggestion_kind(msg["suggestion_id"], data.suggestions._item(msg["suggestion_id"]) is not None), "failed", asker=connection.user.id)  # noqa: SLF001
        data.changed()
        connection.send_error(msg["id"], "refused", str(error))
        return
    if done["kind"] != "ask":
        thread_id = data.history.add(user_id, "you", wording.suggestion_tapped(done["name"]), _thread_for(data, user_id, msg.get("thread_id")))
        title, detail = wording.TAP_STEP
        data.history.add(user_id, "console", done["reply"], thread_id, steps=[{"title": title, "detail": detail}], meta={"route": ROUTE_LOCAL})
        done["thread_id"] = thread_id
    connection.send_result(msg["id"], done)


@websocket_api.websocket_command({vol.Required("type"): "console/today/press", vol.Required("card_id"): str})
@websocket_api.async_response
async def ws_today_press(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A tap on one of the main screen's cards (today.py). The card shows what came of it from the house's own states."""
    try:
        await hass.data[DOMAIN].today.press(msg["card_id"], connection.user.id)
    except HomeAssistantError as error:
        connection.send_error(msg["id"], "failed", str(error))
    except suggestions.Refused as error:
        connection.send_error(msg["id"], "refused", str(error))
    else:
        connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "console/suggestions/keep", vol.Required("suggestion_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_suggestion_keep(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Let a suggested routine run by itself from now on."""
    try:
        connection.send_result(msg["id"], await hass.data[DOMAIN].suggestions.keep(msg["suggestion_id"], connection.user.id))
    except suggestions.Refused as error:
        connection.send_error(msg["id"], "refused", str(error))


@websocket_api.websocket_command({vol.Required("type"): "console/suggestions/dismiss", vol.Required("suggestion_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_suggestion_dismiss(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        connection.send_result(msg["id"], await hass.data[DOMAIN].suggestions.dismiss(msg["suggestion_id"], connection.user.id))
    except suggestions.Refused as error:
        connection.send_error(msg["id"], "refused", str(error))


@websocket_api.websocket_command({vol.Required("type"): "console/picker", vol.Optional("model"): str, vol.Optional("effort"): str})
@websocket_api.require_admin
@callback
def ws_picker(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The models and thinking levels to pick from in the chat, and this person's pick; with `model` and `effort`, pick them."""
    data = hass.data[DOMAIN]
    try:
        if "model" in msg:
            preferences.pick(data, connection.user.id, msg["model"], msg.get("effort", preferences.AUTO))
    except preferences.Refused as error:
        connection.send_error(msg["id"], "refused", str(error))
        return
    connection.send_result(msg["id"], preferences.picker(data, connection.user.id))


# --- AI features (features.py) ----------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): "console/features"})
@callback
def ws_features(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Each AI feature: what it's for, what it tends to cost, what it used this month, and whether it's on."""
    connection.send_result(msg["id"], features.listing(hass, hass.data[DOMAIN]) | {"is_admin": connection.user.is_admin})


@websocket_api.websocket_command(
    {vol.Required("type"): "console/features/set", vol.Required("feature"): vol.In(list(features.BY_KEY)), vol.Required("on"): bool}
)
@websocket_api.require_admin
@callback
def ws_features_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    data = hass.data[DOMAIN]
    try:
        connection.send_result(msg["id"], {"feature": msg["feature"], "on": features.set_on(data, msg["feature"], msg["on"])})
    except TurnedOff as error:
        connection.send_error(msg["id"], "refused", str(error))


@websocket_api.websocket_command(
    {vol.Required("type"): "console/settings/set", vol.Required("setting"): vol.In(list(wording.SETTINGS)), vol.Required("value"): str}
)
@websocket_api.require_admin
@callback
def ws_settings_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The settings a person can also change by asking the chat (preferences.py)."""
    try:
        done = preferences.change(hass.data[DOMAIN], msg["setting"], msg["value"], tapped=True)
    except preferences.Refused as error:
        connection.send_error(msg["id"], "refused", str(error))
        return
    connection.send_result(msg["id"], {"setting": done.setting, "was": done.was, "now": done.now})


@websocket_api.websocket_command({vol.Required("type"): "console/usage/paths"})
@callback
def ws_usage_paths(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """This month's requests and credits by where they came from: the Plan tab's "Where it went".
    Kept on the box; not part of the summary sent to the relay."""
    from .const import PATHS  # noqa: PLC0415
    from .credits import credits  # noqa: PLC0415

    data = hass.data[DOMAIN]
    got = data.paths()
    rows = [{"path": p, "turns": got.get(p, {}).get("turns", 0), "spend_usd": round(got.get(p, {}).get("spend_usd", 0.0), 6),
             "credits": credits(got.get(p, {}).get("spend_usd", 0.0))} for p in PATHS]
    connection.send_result(msg["id"], {"period": data.period, "paths": rows, "credits_used": credits(data.shown_usd)})


# --- usage details (metrics.py) ---------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): "console/metrics"})
@callback
def ws_metrics(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Usage details as the household is shown them: the switch, and `body`, the exact text Console's relay
    is sent when it asks (relay_api.MetricsView answers with the same call)."""
    connection.send_result(msg["id"], metrics.shown(hass, hass.data[DOMAIN]) | {"is_admin": connection.user.is_admin})


@websocket_api.websocket_command({vol.Required("type"): "console/metrics/set", vol.Required("on"): bool})
@websocket_api.require_admin
@callback
def ws_metrics_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    data = hass.data[DOMAIN]
    data.set_switch(metrics.SWITCH, msg["on"])
    connection.send_result(msg["id"], {"on": metrics.on(data)})


@websocket_api.websocket_command({vol.Required("type"): "console/metrics/seen", vol.Required("screen"): vol.In(list(metrics.PLAIN["screens"]))})
@callback
def ws_metrics_seen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One of Console's screens was opened. Which one, from a fixed list, and not when in the day."""
    metrics.seen(hass.data[DOMAIN], msg["screen"], connection.user.id)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "console/update/now"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update_now(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Update now in Console settings: every waiting HACS release, then one restart (updates.py)."""
    from . import updates  # noqa: PLC0415

    data = hass.data[DOMAIN]
    done = await updates.update_all(hass, data, connection.user.name or "An administrator")
    await data.async_save_now()
    connection.send_result(msg["id"], done)


@websocket_api.websocket_command({
    vol.Required("type"): "console/update/answer", vol.Required("kind"): vol.In([offers.RELEASE, offers.STORE]),
    vol.Required("asked_at"): str, vol.Required("answer"): vol.In(offers.ANSWERS)})  # fmt: skip
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update_answer(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The household's answer to an update it was offered (offers.py). On Console's site the owner comes with the
    hub's sign-in. In support mode Console's operator can come with it too, so then it isn't surely the household's."""
    data = hass.data[DOMAIN]
    if data.support.on() and (site := data.data.get("site_sign_in")) and connection.refresh_token_id == site:
        connection.send_error(msg["id"], "not_allowed", wording.UPDATE_IN_SUPPORT)
        return
    if not await data.offers.answer(msg["kind"], msg["asked_at"], msg["answer"], connection.user.name or "An administrator"):
        connection.send_error(msg["id"], "not_found", wording.UPDATE_OFFER_GONE)
        return
    connection.send_result(msg["id"], {"ok": True})


def _in_use(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Browsers:
    """Which of the two this person's side bar shows: the house's phone, or a web browser."""
    data = hass.data[DOMAIN]
    return data.phones if data.phones.has(connection.user.id, msg["browser"]) else data.browsers


@websocket_api.websocket_command({vol.Required("type"): "console/browser/view", vol.Required("browser"): str})
@callback
def ws_browser_view(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The web browser Console is using for this person (browse.py), to watch or use in the chat. Its address is control
    of it, so only they get it, only while it's open, and nothing here keeps it. Or the house's phone (phone.py), whose
    pictures and touches go another way."""
    connection.send_result(msg["id"], _in_use(hass, connection, msg).view(connection.user.id, msg["browser"]))


@websocket_api.websocket_command({vol.Required("type"): "console/browser/drive", vol.Required("browser"): str, vol.Required("mine"): bool, vol.Optional("note", default=""): str})
@callback
def ws_browser_drive(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Take that browser over from the agent (`mine`), or give it back, with a few words for it if there are any."""
    connection.send_result(msg["id"], _in_use(hass, connection, msg).drive(connection.user.id, msg["browser"], msg["mine"], msg["note"]))


@websocket_api.websocket_command({vol.Required("type"): "console/browser/stop", vol.Required("browser"): str})
@websocket_api.async_response
async def ws_browser_stop(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop, from beside the browser itself: whatever Console is doing in it ends, and it closes."""
    await _in_use(hass, connection, msg).halt(connection.user.id, msg["browser"])
    connection.send_result(msg["id"], {"open": False})


@websocket_api.websocket_command({vol.Required("type"): "console/browser/forget"})
@websocket_api.async_response
async def ws_browser_forget(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Erase this person's own saved website sign-ins."""
    gone = await hass.data[DOMAIN].browsers.forget(connection.user.id)
    connection.send_result(msg["id"], {"ok": gone, "says": wording.BROWSER_FORGOTTEN if gone else wording.BROWSER_NOT_FORGOTTEN})
