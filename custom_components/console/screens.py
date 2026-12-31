"""Screens Console puts in front of a person, in the chat, under the reply that brought them (BUILD.md, 9).

Console builds every screen. A model picks which one and for what (the `screen` tool in tools.py), by room and
name, and that is all it does: it never writes a field, and nothing typed into a screen goes back to it. The
screen travels beside the reply as a few names and ids (conversation.py's `Turn.screen`), the way `choices` do, so
nothing in a reply's own words can become one. The card (www/console-sheet.js) then asks the box for it here, and
the box draws it from the house as it is at that moment.

  device   one device, found by room and name: its name, its room, whether it's on the House screens, each thing it
           has (in use or not, shown or hidden), which one is its main control, its own settings, and Remove.
  options  what an integration lets its person change later, a sign-in that stopped working, or where it's reached:
           Home Assistant's own pages for those, walked by installer.py and asked in Console's look.
  secret   one key or password the house needs. It goes from the person's hands to the vault and nowhere else.
  app      a settings screen an adapter describes: plain words for a few of an app's own switches and lists.
  setup    something being added that needs its person (connect.py). Only Console shows this one; no tool asks for it.

Three things are another builder's, and are connected in one place each: the vault (`connect_vault`), the
adapters (`connect_apps`), and Sunrise's `registry_edit` (`_registry`, with `_by_hand` beside it).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import difflib
import logging
import re
from typing import Any

from aiohttp import web
import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, llm
from homeassistant.loader import IntegrationNotFound, async_get_integration

from . import adapters, connect, dashboard, wording
from .const import DOMAIN, LLM_API_SUNRISE, PATH_CHAT
from .installer import OPTIONS, REAUTH, RECONFIGURE
from .state import PATH

_LOGGER = logging.getLogger(__name__)

SHOWS = ("device", "options", "secret", "app")
CHANGES = {"settings": OPTIONS, "sign_in": REAUTH, "connection": RECONFIGURE}  # what the tool calls each change
PARTS = 40  # how many of a device's things one screen lists
FIELDS = 40  # how many settings an app's screen holds
PER_FIELD = 8  # how many things one line of an app's screen can stand for (a setting each speaker has)
MAINS = 500  # how many devices' main controls are remembered
LABEL, SECRET = 80, 4096  # how long a key's label, and a key, can be
NEAREST = 3
# A device's main control, when nobody chose one: the first of these it has (as www/console-screens.js lists them).
FIRST = ("light", "media_player", "climate", "lock", "cover", "fan", "switch", "humidifier", "vacuum", "camera", "assist_satellite",
         "binary_sensor", "sensor")  # fmt: skip
# What an app's setting is drawn as, from the kind of thing that holds it.
KINDS = {"switch": "switch", "input_boolean": "switch", "select": "select", "input_select": "select", "number": "number",
         "input_number": "number", "text": "text", "input_text": "text"}  # fmt: skip
MATCHES = ("domain", "device_class", "translation_key", "entity_category", "platform", "unit")
_HOOKS = "console_screens"


# --- what another builder connects, each in one place ---------------------------------------------------

Put = Callable[..., Awaitable[str]]  # (hass, *, label, kind, site, username, secret) -> the id it's kept under
Find = Callable[[HomeAssistant, str, str], dict[str, Any] | None]  # (hass, app, screen) -> {app, id, title, fields: [{match, say}]}


async def _no_vault(hass: HomeAssistant, *, label: str, kind: str, site: str, username: str, secret: str) -> str:
    """Where a secret goes until the vault is here: nowhere, and it says so."""
    raise HomeAssistantError(wording.SCREEN_NO_VAULT)


def _no_apps(hass: HomeAssistant, app: str, screen: str) -> dict[str, Any] | None:
    """The settings screen an adapter describes, until adapters are here: none."""
    return None


@dataclass
class Hooks:
    put_secret: Put = _no_vault
    app_screen: Find = _no_apps


def _hooks(hass: HomeAssistant) -> Hooks:
    return hass.data.setdefault(_HOOKS, Hooks())


@callback
def connect_vault(hass: HomeAssistant, put: Put) -> None:
    """The vault's way in (vault.py): `put(hass, label=, kind=, site=, username=, secret=)`, which answers with the id
    it keeps the secret under. Until this is called, the secret screen says the house can't keep keys yet."""
    _hooks(hass).put_secret = put


@callback
def connect_apps(hass: HomeAssistant, find: Find) -> None:
    """The adapters' way in: `find(hass, app, screen)` answers with one adapter's settings screen as BUILD.md's
    `screens` has it ({"app", "id", "title", "fields": [{"match": {...}, "say": "..."}]}), or None. `screen` is ""
    for an app's first one."""
    _hooks(hass).app_screen = find


def in_chat() -> bool:
    """Whether this request came from Console's own chat, which is where a screen can be shown."""
    return PATH.get() == PATH_CHAT


def beside(result: Any) -> dict[str, Any] | None:
    """The screen a tool's answer brings, to go beside the reply. None anywhere a screen can't be shown."""
    screen = result.get("screen") if isinstance(result, dict) else None
    return dict(screen) if isinstance(screen, dict) and screen.get("show") and in_chat() else None


# --- which screen: what the tool asks for, by room and name ---------------------------------------------


def _plain(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _device_name(device: dr.DeviceEntry) -> str:
    return device.name_by_user or device.name or ""


def _room(hass: HomeAssistant, area_id: str | None) -> str:
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    return area.name if area else ""


def _devices(hass: HomeAssistant) -> list[dr.DeviceEntry]:
    return [d for d in dr.async_get(hass).devices.values() if not d.disabled_by and d.entry_type is None and _device_name(d)]


def find_device(hass: HomeAssistant, name: str, room: str = "") -> tuple[dr.DeviceEntry | None, str]:
    """The device a person means, by its name and, when two share one, its room. Or None and why, in words."""
    wanted, where = _plain(name), _plain(room)
    known = _devices(hass)
    hits = [d for d in known if _plain(_device_name(d)) == wanted] or [d for d in known if wanted and wanted in _plain(_device_name(d))]
    if where and (there := [d for d in hits if where == _plain(_room(hass, d.area_id))]):
        hits = there
    if len(hits) == 1:
        return hits[0], ""
    if not hits:
        by_plain = {_plain(_device_name(d)): _device_name(d) for d in known}
        near = [by_plain[key] for key in difflib.get_close_matches(wanted, by_plain, n=NEAREST, cutoff=0.6)]
        return None, wording.screen_unknown_device(name, near)
    return None, wording.screen_which_device(name, sorted({_room(hass, d.area_id) or wording.NO_ROOM for d in hits}))


async def find_entry(hass: HomeAssistant, name: str, room: str = ""):
    """What's set up here that a person means: by its own name, by its brand, or by a device it brought."""
    wanted = _plain(name)
    entries = [e for e in hass.config_entries.async_entries() if e.domain != DOMAIN and e.source != "ignore"]
    hits = [e for e in entries if _plain(e.title) == wanted]
    if not hits:
        service, _near = await connect.find(hass, name)
        hits = [e for e in entries if service and e.domain == service.domain]
    if not hits:
        device, _why = find_device(hass, name, room)
        entry = hass.config_entries.async_get_entry(device.config_entry_id) if device and device.config_entry_id else None
        hits = [entry] if entry else []
    if len(hits) == 1:
        return hits[0], ""
    if hits:
        return None, wording.screen_which_entry(name, sorted(e.title for e in hits)[:6])
    by_plain = {_plain(e.title): e.title for e in entries}
    return None, wording.screen_unknown_service(name, [by_plain[key] for key in difflib.get_close_matches(wanted, by_plain, n=NEAREST, cutoff=0.6)])


async def pick(hass: HomeAssistant, args: dict[str, Any]) -> dict[str, Any]:
    """The `screen` tool: which screen to show, from what the agent named. The answer says whether it's shown;
    the screen itself goes beside the reply and is never the agent's to read."""
    show, name, room = str(args.get("show") or ""), str(args.get("name") or "").strip(), str(args.get("room") or "").strip()
    if show not in SHOWS:
        return {"ok": False, "why": wording.SCREEN_KINDS}
    if not in_chat():
        return {"ok": False, "why": wording.SCREEN_NOT_HERE}
    if show == "device":
        device, why = find_device(hass, name, room)
        if device is None:
            return {"ok": False, "why": why}
        screen = {"show": "device", "device": device.id, "title": _device_name(device)}
    elif show == "options":
        how = CHANGES.get(str(args.get("change") or "settings"), OPTIONS)
        entry, why = await find_entry(hass, name, room)
        if entry is None:
            return {"ok": False, "why": why}
        if (how == OPTIONS and not entry.supports_options) or (how == RECONFIGURE and not entry.supports_reconfigure):
            return {"ok": False, "why": wording.screen_no_options(entry.title, how)}
        screen = {"show": "options", "entry": entry.entry_id, "how": how, "title": wording.screen_title(entry.title, how)}
    elif show == "secret":
        if not name:
            return {"ok": False, "why": wording.SCREEN_KINDS}
        screen = {"show": "secret", "label": name[:LABEL], "kind": "key" if args.get("kind") == "key" else "password",
                  "site": str(args.get("site") or "")[:LABEL], "username": str(args.get("username") or "")[:LABEL], "title": name[:LABEL]}
    else:
        found = _hooks(hass).app_screen(hass, name, str(args.get("page") or ""))
        if not found:
            return {"ok": False, "why": wording.SCREEN_NO_APPS}
        screen = {"show": "app", "app": str(found.get("app") or name), "page": str(found.get("id") or ""), "title": str(found.get("title") or name)}
    return {"ok": True, "showing": screen["title"], "note": wording.SCREEN_SHOWN, "screen": screen}


# --- a device ------------------------------------------------------------------------------------------


def _parts(hass: HomeAssistant, device: dr.DeviceEntry) -> list[er.RegistryEntry]:
    """What a device has, the things people use first. Where its app has an adapter in use (adapters.py), what that
    calls noise isn't listed, its main controls come first and its lesser ones last, as everywhere Console lists them."""
    order = {"main": 0, "more": 2}
    rank = lambda e: (bool(e.entity_category), order.get(adapters.role(hass, e.entity_id), 1),  # noqa: E731
                      FIRST.index(e.domain) if e.domain in FIRST else len(FIRST), e.entity_id)  # fmt: skip
    mine = er.async_entries_for_device(er.async_get(hass), device.id, include_disabled_entities=True)
    return sorted((e for e in mine if adapters.shown(hass, e.entity_id)), key=rank)


def _part_name(hass: HomeAssistant, part: er.RegistryEntry) -> str:
    return part.name or part.original_name or wording.SCREEN_PART.get(part.domain) or part.domain.replace("_", " ").capitalize()


def main_of(hass: HomeAssistant, data, device: dr.DeviceEntry) -> str | None:
    """A device's main control: the one its person chose, else the first thing of its that people use."""
    usable = [e for e in _parts(hass, device) if not e.entity_category and not e.disabled_by and not e.hidden_by]
    chosen = data.data.get("mains", {}).get(device.id)
    return chosen if chosen in {e.entity_id for e in usable} else usable[0].entity_id if usable else None


def mains(hass: HomeAssistant, data) -> dict[str, str]:
    """The main controls people chose, for the Devices card. One whose device or thing has gone is dropped."""
    kept, entities = data.data.get("mains", {}), er.async_get(hass)
    live = {d: e for d, e in kept.items() if (entry := entities.async_get(e)) and entry.device_id == d}
    if len(live) != len(kept):
        data.data["mains"] = live
        data.changed()
    return live


async def _removal(hass: HomeAssistant, device: dr.DeviceEntry) -> tuple[str, Any]:
    """How a device can leave: "entry" when it's all its setup brought (the setup goes), "device" when what brought
    it lets one go, else "" (it would only come back)."""
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device.config_entry_id else None
    if entry is None:
        return "device", None  # a leftover: nothing would bring it back
    others = [d for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id) if d.id != device.id and d.entry_type is None]
    if not others:
        return "entry", entry
    return ("device", entry) if entry.supports_remove_device else ("", entry)


async def device_view(hass: HomeAssistant, data, device: dr.DeviceEntry) -> dict[str, Any]:
    parts, main = _parts(hass, device), main_of(hass, data, device)
    controls = [e for e in parts if not e.entity_category and not e.disabled_by]
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device.config_entry_id else None
    how, whole = await _removal(hass, device)
    name = _device_name(device)
    return {
        "show": "device", "device": device.id, "title": name, "name": name, "room": device.area_id or "",
        "maker": " ".join(x for x in (device.manufacturer, device.model) if x),
        "rooms": sorted(({"id": a.id, "name": a.name} for a in ar.async_get(hass).async_list_areas()), key=lambda a: a["name"].lower()),
        "house": any(not e.hidden_by for e in controls), "can_house": bool(controls),
        "parts": [{
            "id": e.entity_id, "name": _part_name(hass, e), "on": not e.disabled_by, "shown": not e.hidden_by, "main": e.entity_id == main,
            "control": not e.entity_category,
            # Turned off by what brought it, or with its whole device: not this screen's to turn on.
            "fixed": e.disabled_by not in (None, er.RegistryEntryDisabler.USER, er.RegistryEntryDisabler.INTEGRATION),
        } for e in parts[:PARTS]],
        "left": max(0, len(parts) - PARTS),
        "more": {"entry": entry.entry_id, "how": OPTIONS, "title": wording.screen_title(entry.title, OPTIONS)} if entry and entry.supports_options else None,
        "remove": {"ask": wording.screen_ask_remove(name, entry.title if how == "entry" and entry else "")} if how else {"cant": wording.screen_cant_remove(name)},
        "words": wording.SCREEN_WORDS,
    }


async def _sunrise(hass: HomeAssistant, user_id: str | None) -> llm.APIInstance | None:
    """Sunrise's tools, as this person. None in a house without Sunrise, or with AI turned off for it."""
    if LLM_API_SUNRISE not in {api.id for api in llm.async_get_apis(hass)}:
        return None
    context = llm.LLMContext(platform=DOMAIN, context=Context(user_id=user_id), language=hass.config.language, assistant="conversation", device_id=None)
    try:
        return await llm.async_get_api(hass, LLM_API_SUNRISE, context)
    except HomeAssistantError:
        return None


async def _registry(hass: HomeAssistant, user_id: str | None, op: str, target: str, value: str | None = None) -> dict[str, Any]:
    """One change to a name, a room, or whether something is in use or shown, through Sunrise's `registry_edit`: it's
    kept in Sunrise's list of changes and can be undone from there. The answer is {"ok", "change_id"} or {"ok": False, "why"}."""
    if (api := await _sunrise(hass, user_id)) is not None:
        try:
            result = await api.async_call_tool(llm.ToolInput(tool_name="registry_edit", tool_args={"op": op, "target": target} | ({"value": value} if value is not None else {})))
        except HomeAssistantError as error:
            return {"ok": False, "why": str(error)}
        told = result.data if isinstance(result.data, dict) else {}
        if not told.get("error"):
            return {"ok": bool(told.get("ok", True)), "change_id": told.get("change_id")}
        if not str(told["error"]).startswith("op is "):  # refused for a reason, not for being an op it hasn't got yet
            return {"ok": False, "why": str(told["error"])}
    return _by_hand(hass, op, target, value)


@callback
def _by_hand(hass: HomeAssistant, op: str, target: str, value: str | None) -> dict[str, Any]:
    """The same change made straight in Home Assistant's registries: not in Sunrise's list of changes, so not undoable
    from there. It's for two houses only. One whose Sunrise is from before `registry_edit` had op=enable, op=disable,
    op=hide and op=show (target: the entity id): those four ops replace the four branches below, and this function
    then only serves the other house, the one without Sunrise, or with AI off, where it also renames and moves."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    entry, device = entities.async_get(target), devices.async_get(target)
    if entry is None and device is None:
        return {"ok": False, "why": wording.SCREEN_GONE}
    if op in ("enable", "disable", "hide", "show") and entry is not None:
        if op == "enable":  # Sunrise: registry_edit op=enable
            entities.async_update_entity(target, disabled_by=None)
        elif op == "disable":  # Sunrise: registry_edit op=disable
            entities.async_update_entity(target, disabled_by=er.RegistryEntryDisabler.USER)
        elif op == "hide":  # Sunrise: registry_edit op=hide
            entities.async_update_entity(target, hidden_by=er.RegistryEntryHider.USER)
        else:  # Sunrise: registry_edit op=show
            entities.async_update_entity(target, hidden_by=None)
    elif op == "rename" and value:
        if entry is not None:
            entities.async_update_entity(target, name=value)
        else:
            devices.async_update_device(target, name_by_user=value)
    elif op == "set_area" and value and ar.async_get(hass).async_get_area(value):
        if entry is not None:
            entities.async_update_entity(target, area_id=value)
        else:
            devices.async_update_device(target, area_id=value)
    else:
        return {"ok": False, "why": wording.SCREEN_FAILED}
    return {"ok": True, "change_id": None}


async def _remove(hass: HomeAssistant, device: dr.DeviceEntry) -> bool:
    """Take a device out of the house, the way Home Assistant's own Delete does. It can't be undone, so it's never
    done without the person's yes to exactly this."""
    how, entry = await _removal(hass, device)
    registry = dr.async_get(hass)
    if how == "entry":
        await hass.config_entries.async_remove(entry.entry_id)
    elif how == "device" and entry is not None:
        try:
            component = await (await async_get_integration(hass, entry.domain)).async_get_component()
        except (ImportError, IntegrationNotFound):
            return False
        if not await component.async_remove_config_entry_device(hass, entry, device):
            return False
    elif not how:
        return False
    if registry.async_get(device.id):
        registry.async_remove_device(device.id)
    return True


async def change_device(hass: HomeAssistant, data, device: dr.DeviceEntry, change: dict[str, Any], user_id: str | None) -> dict[str, Any]:
    """One change from the device screen. Answers with what was done in a line, and the ids to undo it by."""
    op, name = str(change.get("op") or ""), _device_name(device)
    parts = {e.entity_id: e for e in _parts(hass, device)}
    part = parts.get(str(change.get("entity") or ""))
    done: list[dict[str, Any]] = []
    said = ""
    if op == "rename" and (value := str(change.get("value") or "").strip()[:LABEL]) and value != name:
        done, said = [await _registry(hass, user_id, "rename", device.id, value)], wording.screen_renamed(value)
    elif op == "room" and (area := ar.async_get(hass).async_get_area(str(change.get("value") or ""))) and area.id != device.area_id:
        done, said = [await _registry(hass, user_id, "set_area", device.id, area.id)], wording.screen_moved(name, area.name)
    elif op == "house" and isinstance(change.get("value"), bool):
        on = change["value"]
        for control in [e for e in parts.values() if not e.entity_category and not e.disabled_by and bool(e.hidden_by) == on]:
            done.append(await _registry(hass, user_id, "show" if on else "hide", control.entity_id))
        said = wording.screen_house(name, on)
    elif op in ("enable", "disable", "hide", "show") and part is not None:
        done, said = [await _registry(hass, user_id, op, part.entity_id)], wording.screen_part(_part_name(hass, part), op)
    elif op == "main" and part is not None and not part.entity_category:
        kept = data.data.setdefault("mains", {})
        kept.pop(device.id, None)
        kept[device.id] = part.entity_id
        for old in list(kept)[:-MAINS]:
            del kept[old]
        data.changed()
        done, said = [{"ok": True}], wording.screen_part(_part_name(hass, part), "main")
    elif op == "remove" and change.get("yes") is True:
        if not await _remove(hass, device):
            return {"ok": False, "said": wording.screen_cant_remove(name)}
        await dashboard.ensure(hass, data)
        return {"ok": True, "said": wording.screen_removed(name), "over": True}
    if not done:
        return {"ok": False, "said": wording.SCREEN_NO_CHANGE}
    if not all(one.get("ok") for one in done):
        return {"ok": False, "said": next((str(one["why"]) for one in done if one.get("why")), wording.SCREEN_FAILED)}
    if op in ("house", "hide", "show", "enable", "disable", "room", "rename"):
        await dashboard.ensure(hass, data)  # the House screens show what's shown, by its name, in its room
    return {"ok": True, "said": said, "undo": [one["change_id"] for one in done if one.get("change_id")]}


async def undo(hass: HomeAssistant, user_id: str | None, change_ids: list[str]) -> bool:
    """Put back changes this screen made, through Sunrise's `undo`."""
    if (api := await _sunrise(hass, user_id)) is None:
        return False
    fine = bool(change_ids)
    for change_id in reversed(change_ids):
        try:
            result = await api.async_call_tool(llm.ToolInput(tool_name="undo", tool_args={"change_id": change_id}))
        except HomeAssistantError:
            return False
        fine &= not result.error and not (isinstance(result.data, dict) and result.data.get("error"))
    return fine


# --- an app's own settings, as its adapter describes them ----------------------------------------------


def matched(hass: HomeAssistant, match: dict[str, Any]) -> list[er.RegistryEntry]:
    """The things one line of an adapter's screen stands for: every part of `match` that's given must hold.
    The parts are domain, device_class, translation_key, entity_category, platform and unit."""
    want = {k: str(v) for k, v in (match or {}).items() if k in MATCHES and v not in (None, "")}
    if not want or set(match) - set(MATCHES):
        return []  # nothing to go by, or something this version doesn't know: no line, never a wrong one
    out = []
    for entry in er.async_get(hass).entities.values():
        state = hass.states.get(entry.entity_id)
        have = {
            "domain": entry.domain, "device_class": entry.device_class or entry.original_device_class, "translation_key": entry.translation_key,
            "entity_category": entry.entity_category.value if entry.entity_category else None, "platform": entry.platform,
            "unit": entry.unit_of_measurement or (state.attributes.get("unit_of_measurement") if state else None),
        }
        if not entry.disabled_by and entry.domain in KINDS and all(str(have[k]) == v for k, v in want.items()):
            out.append(entry)
    return sorted(out, key=lambda e: e.entity_id)[:PER_FIELD]


def app_fields(hass: HomeAssistant, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """An adapter's `fields` ([{match, say}]) as what the screen draws: each thing that matches, in its plain words,
    as a switch, a list, a number or a line of text, with what it's set to now. One that matches nothing, or isn't
    answering, is left out: a control that can't work isn't drawn."""
    out: list[dict[str, Any]] = []
    devices = dr.async_get(hass)
    for field in fields or []:
        say, found = str(field.get("say") or "").strip(), matched(hass, field.get("match") or {})
        for entry in found if say else []:
            state = hass.states.get(entry.entity_id)
            if state is None or state.state == "unavailable" or (state.state == "unknown" and KINDS[entry.domain] != "text"):
                continue
            device = devices.async_get(entry.device_id) if entry.device_id else None
            kind, has = KINDS[entry.domain], state.attributes
            row: dict[str, Any] = {"id": entry.entity_id, "say": f"{say} ({_device_name(device)})" if len(found) > 1 and device else say, "kind": kind}
            if kind == "switch":
                row["value"] = state.state == "on"
            elif kind == "select":
                row |= {"value": state.state, "options": [str(o) for o in has.get("options") or []][:200]}
            elif kind == "number":
                row |= {"value": state.state, "min": has.get("min"), "max": has.get("max"), "step": has.get("step"), "unit": has.get("unit_of_measurement") or ""}
            else:
                hidden = has.get("mode") == "password"
                row |= {"value": "" if hidden or state.state in ("unavailable", "unknown") else state.state, "hidden": hidden, "max": has.get("max")}
            out.append(row)
    return out[:FIELDS]


def app_view(hass: HomeAssistant, screen: dict[str, Any]) -> dict[str, Any] | None:
    found = _hooks(hass).app_screen(hass, str(screen.get("app") or ""), str(screen.get("page") or ""))
    if not found:
        return None
    return {"show": "app", "app": screen.get("app"), "page": screen.get("page"), "title": str(found.get("title") or screen.get("title") or ""),
            "fields": app_fields(hass, found.get("fields") or []), "words": wording.SCREEN_WORDS}


async def change_app(hass: HomeAssistant, screen: dict[str, Any], change: dict[str, Any], user_id: str | None) -> dict[str, Any]:
    """Set one of an app's settings, as the person who tapped it. Only a thing its screen really shows can be set."""
    view = app_view(hass, screen)
    row = next((f for f in (view or {}).get("fields", []) if f["id"] == change.get("entity")), None)
    if row is None:
        return {"ok": False, "said": wording.SCREEN_GONE}
    domain, value, kind = row["id"].partition(".")[0], change.get("value"), row["kind"]
    if kind == "switch" and isinstance(value, bool):
        action, more, shown = "turn_on" if value else "turn_off", {}, wording.SCREEN_WORDS["on" if value else "off"]
    elif kind == "select" and value in row["options"]:
        action, more, shown = "select_option", {"option": value}, str(value)
    elif kind == "number" and re.fullmatch(r"-?\d+(\.\d+)?", str(value)):
        action, more, shown = "set_value", {"value": float(value)}, f"{value} {row['unit']}".strip()
    elif kind == "text" and isinstance(value, str):
        action, more, shown = "set_value", {"value": value}, "•••" if row["hidden"] else value[:LABEL]
    else:
        return {"ok": False, "said": wording.SCREEN_FAILED}
    try:
        await hass.services.async_call(domain, action, {"entity_id": row["id"]} | more, blocking=True, context=Context(user_id=user_id))
    except (HomeAssistantError, vol.Invalid, ValueError):
        return {"ok": False, "said": wording.SCREEN_FAILED}
    return {"ok": True, "said": wording.screen_set(row["say"], shown)}


# --- what the card asks of the box ---------------------------------------------------------------------

_SCREEN = vol.Schema({vol.Required("show"): str}, extra=vol.ALLOW_EXTRA)


@callback
def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_open, ws_change, ws_undo, ws_mains):
        websocket_api.async_register_command(hass, command)
    hass.http.register_view(SecretView())


async def opened(hass: HomeAssistant, data, screen: dict[str, Any], user_id: str | None, language: str) -> dict[str, Any]:
    """A screen as the card draws it, built now from the house. {"gone": why} when what it was about isn't there."""
    show = screen.get("show")
    if show == "device":
        device = dr.async_get(hass).async_get(str(screen.get("device") or ""))
        return await device_view(hass, data, device) if device else {"gone": wording.SCREEN_GONE}
    if show == "options":
        entry = hass.config_entries.async_get_entry(str(screen.get("entry") or ""))
        how = screen.get("how") if screen.get("how") in (OPTIONS, REAUTH, RECONFIGURE) else OPTIONS
        setup = await data.installer.change(entry.entry_id, how, user_id, language) if entry else None
        if setup is None:
            return {"gone": wording.screen_no_options(entry.title, how) if entry else wording.SCREEN_GONE}
        return {"show": "setup", "title": wording.screen_title(entry.title, how), "setup": setup.view()}
    if show == "secret":
        ready = _hooks(hass).put_secret is not _no_vault
        return {"show": "secret", "title": str(screen.get("label") or "")[:LABEL], "label": str(screen.get("label") or "")[:LABEL],
                "kind": "key" if screen.get("kind") == "key" else "password", "site": str(screen.get("site") or "")[:LABEL],
                "username": str(screen.get("username") or "")[:LABEL], "help": wording.SCREEN_SECRET_HELP, "words": wording.SCREEN_WORDS,
                **({} if ready else {"gone": wording.SCREEN_NO_VAULT})}
    if show == "app":
        return app_view(hass, screen) or {"gone": wording.SCREEN_NO_APPS}
    return {"gone": wording.SCREEN_GONE}


@websocket_api.websocket_command({vol.Required("type"): "console/screen/open", vol.Required("screen"): _SCREEN})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_open(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Open a screen. What it shows is built here, from what the screen names: nothing the reply carried is drawn as it came."""
    connection.send_result(msg["id"], await opened(hass, hass.data[DOMAIN], msg["screen"], connection.user.id, hass.config.language))


@websocket_api.websocket_command({vol.Required("type"): "console/screen/change", vol.Required("screen"): _SCREEN, vol.Required("change"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_change(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One change from a device's screen or an app's. A secret never comes this way (SecretView)."""
    data, screen, user_id = hass.data[DOMAIN], msg["screen"], connection.user.id
    if screen["show"] == "device":
        device = dr.async_get(hass).async_get(str(screen.get("device") or ""))
        if device is None:
            connection.send_result(msg["id"], {"ok": False, "said": wording.SCREEN_GONE, "over": True})
            return
        came = await change_device(hass, data, device, msg["change"], user_id)
        device = dr.async_get(hass).async_get(device.id)
        connection.send_result(msg["id"], came | ({"view": await device_view(hass, data, device)} if device and not came.get("over") else {}))
    elif screen["show"] == "app":
        came = await change_app(hass, screen, msg["change"], user_id)
        connection.send_result(msg["id"], came | {"view": app_view(hass, screen)})
    else:
        connection.send_result(msg["id"], {"ok": False, "said": wording.SCREEN_FAILED})


@websocket_api.websocket_command({vol.Required("type"): "console/screen/undo", vol.Required("change_ids"): [str], vol.Optional("screen"): _SCREEN})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_undo(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    data, screen = hass.data[DOMAIN], msg.get("screen") or {}
    fine = await undo(hass, connection.user.id, msg["change_ids"][:PARTS])
    if fine:
        await dashboard.ensure(hass, data)
    device = dr.async_get(hass).async_get(str(screen.get("device") or "")) if screen.get("show") == "device" else None
    connection.send_result(msg["id"], {"ok": fine, "said": wording.SCREEN_UNDONE if fine else wording.SCREEN_NOT_UNDONE}
                           | ({"view": await device_view(hass, data, device)} if device else {}))


@websocket_api.websocket_command({vol.Required("type"): "console/screen/mains"})
@callback
def ws_mains(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Each device's main control that somebody chose, for the Devices card."""
    connection.send_result(msg["id"], {"mains": mains(hass, hass.data[DOMAIN])})


class SecretView(HomeAssistantView):
    """A key or password, from the person's hands to the vault. Over plain HTTP, as a setup's answers are, because
    Home Assistant's WebSocket can write what it receives to its log. Nothing here logs, keeps or answers with it."""

    url = "/api/console/screen/secret"
    name = "api:console:screen:secret"

    async def post(self, request: web.Request) -> web.Response:
        hass = request.app["hass"]
        if not request["hass_user"].is_admin:
            return self.json_message(wording.SCREEN_ADMIN, 403)
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self.json_message(wording.SCREEN_FAILED, 400)
        label, secret = str(body.get("label") or "").strip()[:LABEL], body.get("secret")
        if not label or not isinstance(secret, str) or not secret or len(secret) > SECRET:
            return self.json_message(wording.SCREEN_SECRET_EMPTY, 400)
        try:
            await _hooks(hass).put_secret(hass, label=label, kind="key" if body.get("kind") == "key" else "password",
                                          site=str(body.get("site") or "")[:LABEL], username=str(body.get("username") or "")[:LABEL], secret=secret)
        except HomeAssistantError as error:
            words = str(error) if str(error) == wording.SCREEN_NO_VAULT else wording.SCREEN_FAILED  # never an error's own text: it could hold the secret
            return self.json_message(words, 503 if words == wording.SCREEN_NO_VAULT else 400)
        return self.json({"ok": True, "said": wording.screen_secret_saved(label)})
