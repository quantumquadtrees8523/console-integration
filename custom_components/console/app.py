"""The tool `app`: what an app can do beyond what any device of its kind does, offered from its adapter (adapters.py).

An adapter's actions are data: an id, plain words, a Home Assistant action and what it needs. `list` tells the
agent what a device found by room and name can do. `run` does one of them:

- the action's data is filled in from the arguments, each checked against its type and its choices;
- the action is the integration's own or one of the device's own entities' kind, and it is run on that device's
  entities only: an adapter never says which things, Console does;
- the house rules are asked first (kept.py), and locks, alarms, garage doors, gates and heat ask the person
  first, whatever the adapter says;
- it goes through Sunrise's `act` where that can do it, so it is read back and can be undone like anything else
  Console switches; where it can't (an action of the integration's own, a control the household hasn't exposed
  by itself), Console runs it as the person and reads the device back itself;
- it is CHECKED only when the device showed it. Anything else is said as it is.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import probatio as vol

from homeassistant.core import HomeAssistant, State, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, llm

from . import adapters, kept, wording
from .const import DOMAIN, LLM_API_SUNRISE
from .plain import _key, guarded

CUTOFF_S = 10  # how long an action gets, and how long the device has to show it
ASKED_S = 600  # how long a yes can still be given to what was asked
ASKED = 50  # questions waiting for a yes, at most
HEAT = ("climate", "water_heater")
ASKS_FIRST = ("lock", "alarm_control_panel", *HEAT)  # with a garage door or a gate (plain.guarded): always the person's yes
DOWN = ("unavailable", "unknown")
_BLANK = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class Wrong(Exception):
    """Something about the request that the agent can put right; its words are for the agent."""


def _exposed(hass: HomeAssistant, entity_id: str) -> bool:
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose  # noqa: PLC0415

    try:
        return async_should_expose(hass, "conversation", entity_id)
    except KeyError:  # the exposure settings aren't loaded: nothing is offered
        return False


class Apps:
    """The devices in this house whose app has abilities of its own, and the yeses still waited for."""

    def __init__(self, hass: HomeAssistant, found: adapters.Adapters) -> None:
        self.hass, self.adapters = hass, found
        self._asked: dict[tuple[Any, ...], tuple[str | None, float]] = {}  # what was asked -> (in which request, until when)

    def any(self) -> bool:
        """Whether some device here has abilities of its app's own."""
        return any((self.adapters.of(name) or {}).get("actions") for name in self.adapters.state)

    def offered_now(self) -> bool:
        """Whether a model is shown the tool: when there is something to run, or a way to ask for an app to be fitted."""
        return self.any() or self.adapters._token() is not None  # noqa: SLF001

    # --- which device -----------------------------------------------------------------------------------------

    def _mains(self, device_id: str, record: dict[str, Any]) -> list[str]:
        """The controls a device is known by: its adapter's main ones, or all of them where it names none."""
        return self.adapters.entities_for(device_id, role="main" if (record.get("shape") or {}).get("main") else None)

    def devices(self, room: str = "", name: str = "") -> list[dict[str, Any]]:
        """Devices with abilities, by room and name. Only ones the household lets its assistants use: a device none
        of whose main controls is exposed to Assist isn't found."""
        areas, wanted_room, wanted = ar.async_get(self.hass), _key(room), _key(name)
        out = []
        for device in dr.async_get(self.hass).devices:
            record = self.adapters.for_device(device.id)
            if device.disabled_by or not record or not record.get("actions"):
                continue
            mains = [eid for eid in self._mains(device.id, record) if _exposed(self.hass, eid)]
            if not mains:
                continue
            area = areas.async_get_area(device.area_id) if device.area_id else None
            names = {_key(device.name_by_user or device.name or ""), *(_key(s.name) for eid in mains if (s := self.hass.states.get(eid)))}
            if wanted_room and (area is None or _key(area.name) != wanted_room):
                continue
            if wanted and not any(wanted == known or (known and (wanted in known or known in wanted)) for known in names):
                continue
            out.append({"id": device.id, "room": area.name if area else None, "name": device.name_by_user or device.name or "", "record": record,
                        "exact": wanted in names})  # fmt: skip
        exact = [row for row in out if row["exact"]]
        return sorted(exact or out, key=lambda row: (row["room"] or "~", row["name"]))

    def _other(self, room: str, name: str) -> str | None:
        """The integration of a device by that name that has no abilities Console knows of."""
        areas, wanted_room, wanted = ar.async_get(self.hass), _key(room), _key(name)
        for device in dr.async_get(self.hass).devices:
            area = areas.async_get_area(device.area_id) if device.area_id else None
            if not wanted or _key(device.name_by_user or device.name or "") != wanted or (wanted_room and (area is None or _key(area.name) != wanted_room)):
                continue
            if self.adapters.for_device(device.id) is None and any(_exposed(self.hass, e.entity_id) for e in er.async_entries_for_device(er.async_get(self.hass), device.id)):
                entry = next((e for i in device.config_entries if (e := self.hass.config_entries.async_get_entry(i))), None)
                return entry.domain if entry else None
        return None

    # --- list -------------------------------------------------------------------------------------------------

    async def offered(self, room: str, name: str) -> dict[str, Any]:
        found = self.devices(room, name)
        if not found:
            if (room or name) and (integration := self._other(room, name)) and integration not in self.adapters.state:
                await self.adapters.look(integration, tell=True)
                waiting = (self.adapters.asked.get(integration) or {}).get("tell")
                return {"apps": [], "say": wording.APP_WANTED if waiting else wording.APP_NOT_WANTED}
            return {"apps": [], "say": wording.APP_NO_SUCH}
        apps: dict[str, dict[str, Any]] = {}
        for row in found[:40]:
            record = row["record"]
            app = apps.setdefault(record["integration"], {
                "app": await self.adapters._name(record["integration"]),  # noqa: SLF001
                "actions": [{"id": a["id"], "say": a["say"]} | ({"args": a["args"]} if a.get("args") else {})
                            | ({"asks_first": True} if a.get("asks_first") else {}) for a in record["actions"]],
                "devices": [],
            })  # fmt: skip
            app["devices"].append({"room": row["room"], "name": row["name"]})
        return {"apps": list(apps.values()), "say": "Run one with op=run: room, name, action (its id) and args."}

    # --- run --------------------------------------------------------------------------------------------------

    def _filled(self, action: dict[str, Any], args: dict[str, Any], device: dr.DeviceEntry, integration: str) -> dict[str, Any]:
        """The action's data with what the agent gave put in. Every argument is one the action names, of its type
        and among its choices; a blank nobody filled is an error, never sent as it is."""
        known = action.get("args") or {}
        if strange := sorted(set(args) - set(known)):
            raise Wrong(f"{action['id']} takes {', '.join(known) or 'no args'}, not {', '.join(strange)}")
        for name, value in args.items():
            kind, options = known[name]["type"], known[name].get("options")
            fits = {"string": isinstance(value, str), "boolean": isinstance(value, bool),
                    "number": isinstance(value, (int, float)) and not isinstance(value, bool)}[kind]  # fmt: skip
            if not fits or (isinstance(value, str) and (len(value) > 500 or not value.strip())):
                raise Wrong(f"{name} must be a {kind}")
            if options and value not in options:
                raise Wrong(f"{name} must be one of: {', '.join(map(str, options))}")
        entry = next((e for i in device.config_entries if (e := self.hass.config_entries.async_get_entry(i)) and e.domain == integration), None)
        given = {**args, "config_entry_id": entry.entry_id if entry else None, "device_id": device.id}

        def fill(value: Any) -> Any:
            if isinstance(value, dict):
                return {key: fill(inner) for key, inner in value.items()}
            if isinstance(value, list):
                return [fill(inner) for inner in value]
            if not isinstance(value, str):
                return value
            if (whole := _BLANK.fullmatch(value)) and given.get(whole[1]) is not None:
                return given[whole[1]]  # as the kind it is: a number stays a number
            if missing := [blank for blank in _BLANK.findall(value) if given.get(blank) is None]:
                raise Wrong(f"{action['id']} needs args: {', '.join(dict.fromkeys(missing))}")
            return _BLANK.sub(lambda blank: str(given[blank[1]]), value)

        return fill(action.get("data") or {})

    def _targets(self, action: dict[str, Any], device_id: str, integration: str) -> list[str]:
        """The device's own entities an action is run on. Its kind of action is the integration's own, or theirs."""
        domain, on = action["service"].partition(".")[0], action.get("on", "main")
        if on == "none":
            if domain != integration:
                raise Wrong(f"{action['id']} isn't one of this app's own actions, so Console won't run it")
            return []
        targets = [eid for eid in self.adapters.entities_for(device_id, role=on) if domain in (integration, eid.partition(".")[0])]
        if not targets:
            raise Wrong(f"this device has nothing {action['id']} can be done on")
        return targets

    def _asks(self, action: dict[str, Any], record: dict[str, Any], device_id: str, targets: list[str]) -> bool:
        """Whether the person says yes first. The adapter can ask for that; it can never waive it."""
        if action.get("asks_first") or action["service"].partition(".")[0] in ASKS_FIRST:
            return True
        if any(eid.partition(".")[0] in ASKS_FIRST or guarded(self.hass, eid) for eid in targets):
            return True
        if targets:
            return False
        # An action of the app's own, on no entity: nobody can tell from here what it moves. Where the device is a
        # lock, an alarm, a garage door, a gate or heat, that's enough to ask.
        mine = [e.entity_id for e in er.async_entries_for_device(er.async_get(self.hass), device_id)]
        return (record.get("shape") or {}).get("kind") in ("locks", "climate") or any(eid.partition(".")[0] in ASKS_FIRST or guarded(self.hass, eid) for eid in mine)

    def _said_yes(self, key: tuple[Any, ...], request: str | None, confirmed: bool) -> bool:
        """Whether this exact thing was asked in an earlier request and not long ago. Asking is remembered here."""
        now = time.monotonic()
        self._asked = {k: v for k, v in self._asked.items() if v[1] > now}
        asked = self._asked.get(key)
        if confirmed and asked is not None and asked[0] != request:
            del self._asked[key]
            return True
        if asked is None:
            while len(self._asked) >= ASKED:
                self._asked.pop(next(iter(self._asked)))
            self._asked[key] = (request, now + ASKED_S)
        return False

    async def run(self, room: str, name: str, action_id: str, args: dict[str, Any], confirmed: bool, llm_context: llm.LLMContext) -> dict[str, Any]:
        context = llm_context.context
        user_id = context.user_id if context else None
        found = self.devices(room, name)
        if len(found) != 1:
            if not found:
                return {"error": wording.APP_NO_SUCH}
            return {"error": "More than one fits. Say which, by room and name.", "which": [{"room": r["room"], "name": r["name"]} for r in found[:20]]}
        row, record = found[0], found[0]["record"]
        action = next((a for a in record["actions"] if a["id"] == action_id), None)
        if action is None:
            return {"error": f"It has no action {action_id!r}. Its actions: {', '.join(a['id'] for a in record['actions'])}."}
        device = dr.async_get(self.hass).async_get(row["id"])
        domain, _, service = action["service"].partition(".")
        try:
            data = self._filled(action, args, device, record["integration"])
            targets = self._targets(action, device.id, record["integration"])
        except Wrong as wrong:
            return {"error": str(wrong)}
        if not self.hass.services.has_service(domain, service):
            return {"error": f"This Home Assistant has no {action['service']} right now."}
        # The house rules, on the things it is run on and on any it names (say, a speaker to join).
        named = [text for text in adapters._strings(data) if self.hass.states.get(text) is not None]  # noqa: SLF001
        if (held := await kept.holds(self.hass, user_id)) and (why := held([*targets, *named], action["service"])):
            return {"results": [{"name": row["name"], "result": "ADMIN ONLY", "why": why}], "say": wording.APP_SAY}
        answers = self.hass.services.supports_response(domain, service) is SupportsResponse.ONLY  # an action that only answers
        sunrise = await self._sunrise(llm_context) if targets and not answers and all(_exposed(self.hass, eid) for eid in targets) else None
        people = getattr(self.hass.data[DOMAIN], "logins", None)
        if sunrise is None and people is not None and people.is_guest(user_id):
            return {"results": [{"name": row["name"], "result": "NOT ALLOWED", "why": wording.APP_GUEST}], "say": wording.APP_SAY}
        if self._asks(action, record, device.id, targets):
            key = (user_id, device.id, action["id"], json.dumps(data, sort_keys=True, default=str))
            if not self._said_yes(key, context.id if context else None, confirmed):
                return {"status": "ask_first", "ask": wording.app_ask_first(action["say"], row["name"]), "choices": [wording.APP_YES, wording.APP_NO],
                        "say": wording.APP_NOT_ASKED}  # fmt: skip
            confirmed = True
        else:
            confirmed = False
        if sunrise is not None:
            try:
                came = await sunrise.async_call_tool(llm.ToolInput(tool_name="act", tool_args={"action": action["service"], "entity_ids": targets}
                                                                   | ({"data": data} if data else {}) | ({"confirmed": True} if confirmed else {})))  # fmt: skip
            except HomeAssistantError as refused:
                return {"results": [{"name": row["name"], "result": "REFUSED", "why": str(refused)[:200]}], "say": wording.APP_SAY}
            came = getattr(came, "data", came)
            return (came if isinstance(came, dict) else {"results": [{"name": row["name"], "result": "NOT CONFIRMED"}]}) | {"say": wording.APP_SAY}
        return await self._direct(row["name"], device.id, domain, service, data, targets, context) | {"say": wording.APP_SAY}

    async def _sunrise(self, llm_context: llm.LLMContext) -> llm.APIInstance | None:
        try:
            return await llm.async_get_api(self.hass, LLM_API_SUNRISE, llm_context)
        except HomeAssistantError:
            return None

    async def _direct(self, name: str, device_id: str, domain: str, service: str, data: dict[str, Any], targets: list[str], context) -> dict[str, Any]:
        """Run it as the person, and believe it only when the device showed it: one of the things it was run on
        changed, or (an action that only answers) the device answered."""
        watched = targets or [e.entity_id for e in er.async_entries_for_device(er.async_get(self.hass), device_id) if not e.disabled_by]
        before: dict[str, State | None] = {eid: self.hass.states.get(eid) for eid in watched}
        down = [eid for eid in targets if before[eid] is None or before[eid].state == "unavailable"]
        if targets and len(down) == len(targets):
            return {"results": [{"name": name, "result": "UNREACHABLE", "why": "it reads unavailable, so it wasn't tried"}]}
        answers = self.hass.services.supports_response(domain, service) is not SupportsResponse.NONE
        started, error, answer = time.monotonic(), None, None
        try:
            async with asyncio.timeout(CUTOFF_S):
                answer = await self.hass.services.async_call(
                    domain, service, data, blocking=True, context=context, return_response=answers,
                    target={"entity_id": [eid for eid in targets if eid not in down]} if targets else None,
                )  # fmt: skip
        except Unauthorized:
            return {"results": [{"name": name, "result": "NOT ALLOWED", "why": "Home Assistant doesn't let this account do that"}]}
        except TimeoutError:
            error = "it didn't finish in time"
        except (HomeAssistantError, ValueError, vol.Invalid) as failed:
            error = str(failed)[:200]

        def showed() -> bool:
            return any((now := self.hass.states.get(eid)) is not None and (was is None or now.last_updated > was.last_updated) for eid, was in before.items())

        while error is None and not answers and not showed() and time.monotonic() - started < CUTOFF_S:
            await asyncio.sleep(0.2)
        done = error is None and (bool(answer) if answers else showed())
        row = {"name": name, "result": "CHECKED" if done else "NOT CONFIRMED"} | ({"error": error} if error else {})
        if done and answers:
            said = json.dumps(answer, default=str)
            row["answer"] = answer if len(said) <= 4000 else said[:4000] + "…"
        return {"results": [row]}


def hint(hass: HomeAssistant) -> str:
    """One line for the agent's list of things: which devices have abilities of their app's own."""
    apps = getattr(hass.data.get(DOMAIN), "apps", None)
    names = [f"{row['name']} ({row['room']})" if row["room"] else row["name"] for row in apps.devices()[:12]] if apps is not None and apps.any() else []
    return f"\nMore than switching, through the app tool (op=list says what): {', '.join(names)}." if names else ""


class AppTool(llm.Tool):
    """An app's own abilities, from its adapter."""

    integration = DOMAIN
    name = "app"
    title = "An app's own ability"
    description = (
        "What some devices' own apps can do beyond switching them, in each app's own words. op=list: the devices with such "
        "abilities and each action's id, what it does and the args it takes; give room and name for one device. op=run "
        "needs room, name, action (the id) and args by name. A result of CHECKED means the device showed it; say anything "
        "else as it reads. status=ask_first: the person must say yes to exactly this first; your turn ends with the "
        "question, and after their yes you call it again with confirmed=true. Find a device by its room and name."
    )
    parameters = vol.Schema(
        {
            vol.Required("op", description="list or run"): vol.In(["list", "run"]),
            vol.Optional("room", description="the room the device is in"): str,
            vol.Optional("name", description="the device's name"): str,
            vol.Optional("action", description="for op=run: the action's id, from op=list"): str,
            vol.Optional("args", description="for op=run: what the action takes, by name"): dict,
            vol.Optional("confirmed", description="true only after the person said yes to exactly this"): bool,
        }
    )
    annotations = llm.ToolAnnotations(read_only=False, destructive=True, idempotent=False, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        args = dict(tool_input.tool_args or {})
        apps: Apps = hass.data[DOMAIN].apps
        room, name = str(args.get("room") or "").strip(), str(args.get("name") or "").strip()
        if args.get("op") == "list":
            return llm.ToolResult(data=await apps.offered(room, name), error=False)
        if not name or not args.get("action"):
            return llm.ToolResult(data={"error": "op=run needs name and action. op=list shows what there is."}, error=False)
        given = args.get("args") if isinstance(args.get("args"), dict) else {}
        return llm.ToolResult(data=await apps.run(room, name, str(args["action"]), given, bool(args.get("confirmed")), llm_context), error=False)
