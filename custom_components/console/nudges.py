"""Nudges: what Console tells the household's phones, and its desktop app (desktop.py), without being asked.

- **A suggested routine is waiting** (suggestions.py): one push, with how many are waiting on the app's
  badge. A tap opens the Home dashboard, where the chat has them.
- **Something in the house stopped answering** (Sunrise's `watch`, which listens at home with no model and
  fires `sunrise_problem` / `sunrise_problem_cleared` on Home Assistant's own bus): one push per problem
  with two buttons, **Try to fix** and **Show me how**. Only a tap spends anything: it is one turn of the
  cloud agent following Sunrise's `device-diagnosis`, and its answer comes back as a push and in Home
  Assistant's notifications. A lock, alarm or garage door only ever gets **Show me how**. When the thing
  answers again the push is taken back and a short one says so.
- **Quiet hours** (22:00 to 07:00 unless changed): nothing is pushed; what would have been is held and sent
  once at the end of quiet hours, the newest of each kind only.
- **Setting up this house** is on Console's site only, for its owner (`setup` in the status report, the
  relay's protocol/tunnel.md). Nothing in the house asks anyone to connect or download anything.

Console keeps, per problem: its id, name and when it was told. Nothing a person said. Words are in wording.py."""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from . import knows, wording
from .const import PATH_ASSIST
from .stop import Stop
from .tasks import FIX as FIX_TASK

_LOGGER = logging.getLogger(__name__)

PROBLEM, CLEARED = "sunrise_problem", "sunrise_problem_cleared"
TAPPED = "mobile_app_notification_action"
FIX, HOW = "CONSOLE_FIX__", "CONSOLE_HOW__"
QUIET = ("22:00", "07:00")
HOME = "/console-home"
PROBLEMS_KEPT = 40
OTHER_AGENTS = "other_agents"


def fresh() -> dict[str, Any]:
    return {"quiet": list(QUIET), "held": {}, "problems": {}, "claude": False}


def _minutes(clock: str) -> int:
    hour, _, minute = clock.partition(":")
    return int(hour) * 60 + int(minute or 0)


def in_quiet(now: datetime, quiet: list[str] | tuple[str, str]) -> bool:
    """Whether `now` (the house's own time) falls in quiet hours, which may run past midnight."""
    start, end, minute = _minutes(quiet[0]), _minutes(quiet[1]), now.hour * 60 + now.minute
    if start == end:
        return False
    return start <= minute < end if start < end else minute >= start or minute < end


class Nudges:
    def __init__(self, hass: HomeAssistant, data) -> None:
        self.hass = hass
        self.data = data
        self._stop: list = []

    @property
    def state(self) -> dict[str, Any]:
        stored = self.data.data.setdefault("nudges", fresh())
        for key, value in fresh().items():
            stored.setdefault(key, value)
        return stored

    @callback
    def start(self) -> None:
        end = _minutes(self.state["quiet"][1])
        self._stop = [
            self.hass.bus.async_listen(PROBLEM, self._problem),
            self.hass.bus.async_listen(CLEARED, self._cleared),
            self.hass.bus.async_listen(TAPPED, self._tapped),
            async_track_time_change(self.hass, self._morning, hour=end // 60, minute=end % 60, second=0),
        ]

    @callback
    def stop(self) -> None:
        for stop in self._stop:
            stop()
        self._stop = []

    @callback
    def set_quiet(self, start: str, end: str) -> None:
        """New quiet hours; the same time twice means none. What was held goes out at the new end."""
        self.state["quiet"] = [start, end]
        self.data.changed()
        if self._stop:  # the morning's clock was set for the old end
            self.stop()
            self.start()

    # --- sending ----------------------------------------------------------------------------------

    def _phones(self) -> list[str]:
        return sorted(s for s in self.hass.services.async_services().get("notify", {}) if s.startswith("mobile_app_"))

    def badge(self) -> int:
        """What the app's badge counts: suggested routines waiting, and problems nobody has dealt with."""
        return self.data.suggestions.waiting() + len(self.state["problems"])

    async def push(self, tag: str, title: str, message: str, *, actions: list[dict[str, str]] | None = None, url: str = HOME, now: bool = False,
                   stands: bool = False, belled: bool = False, managers: bool = False) -> str:
        """One push to every phone with the Companion app. In quiet hours it is held (the newest per tag)
        unless `now`: the answer to a button someone just pressed is never held. Returns sent, held or none.
        For the desktop app: `stands` is true until it's taken back, and `belled` is also in Home Assistant's own
        notifications, which the app shows by itself."""
        note = {"tag": tag, "title": title, "message": message, "actions": actions or [], "url": url, "stands": stands, "belled": belled, "managers": managers}
        if not now and in_quiet(dt_util.as_local(self.data.now()), self.state["quiet"]):
            self.state["held"][tag] = note
            self.data.changed()
            return "held"
        return await self._send(note)

    async def _send(self, note: dict[str, Any]) -> str:
        if not note.get("belled"):
            self.data.desktops.tell(note, stands=bool(note.get("stands")))
        phones = self._phones()
        if note.get("managers"):
            theirs = await self._managers_phones()
            phones = [phone for phone in phones if phone in theirs]
        extra: dict[str, Any] = {"tag": note["tag"], "group": "console", "url": note["url"], "clickAction": note["url"], "push": {"badge": self.badge()}}
        if note["actions"]:
            extra["actions"] = note["actions"]
        for service in phones:
            try:
                await self.hass.services.async_call("notify", service, {"title": note["title"], "message": note["message"], "data": extra}, blocking=False)
            except Exception:  # noqa: BLE001 (one phone that can't be reached mustn't stop the others)
                _LOGGER.warning("Console: couldn't send a notification to %s", service)
        return "sent" if phones else "none"

    async def _take_back(self, tag: str) -> None:
        self.state["held"].pop(tag, None)
        self.data.desktops.take_back(tag)
        for service in self._phones():
            try:
                await self.hass.services.async_call("notify", service, {"message": "clear_notification", "data": {"tag": tag, "push": {"badge": self.badge()}}}, blocking=False)
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Console: couldn't clear a notification on %s", service)

    async def _managers_phones(self) -> set[str]:
        """The phones of the people who manage this house."""
        from .connect import phones_of  # noqa: PLC0415

        return {action for user in await self.hass.auth.async_get_users() if user.is_admin and user.is_active
                for action in phones_of(self.hass, user.id)}

    async def manage(self, tag: str, title: str, message: str, url: str) -> None:
        """Something only the people who manage this house can answer: to their phones and nobody else's, and in
        Home Assistant's own notifications for one of them without the app. Quiet hours hold the phones."""
        await self._bell(tag, title, f"{message} [{wording.OPEN_IT}]({url})")
        await self.push(tag, title, message, url=url, belled=True, managers=True)

    async def unmanage(self, tag: str) -> None:
        if "dismiss" in self.hass.services.async_services().get("persistent_notification", {}):
            await self.hass.services.async_call("persistent_notification", "dismiss", {"notification_id": tag}, blocking=False)
        await self._take_back(tag)

    async def _morning(self, _now: datetime | None = None) -> None:
        """Quiet hours are over: what was held goes out, each kind once."""
        held, self.state["held"] = dict(self.state["held"]), {}
        self.data.changed()
        for note in held.values():
            await self._send(note)

    async def _bell(self, note_id: str, title: str, message: str) -> None:
        if "create" in self.hass.services.async_services().get("persistent_notification", {}):
            await self.hass.services.async_call(
                "persistent_notification", "create", {"notification_id": note_id, "title": title, "message": message}, blocking=False
            )

    # --- a suggested routine is waiting --------------------------------------------------------------

    @callback
    def suggested(self, names: list[str], waiting: int) -> None:
        if names:
            self.hass.async_create_task(self.push("console_suggestions", wording.nudge_suggested_title(len(names)), wording.nudge_suggested(names, waiting), stands=True))

    # --- something stopped answering ---------------------------------------------------------------

    async def _problem(self, event: Event) -> None:
        problem = dict(event.data)
        pid, name = str(problem.get("id") or ""), str(problem.get("name") or "")
        if not pid or not name or pid in self.state["problems"]:
            return
        problems = self.state["problems"]
        problems[pid] = {"name": name, "kind": problem.get("kind") or "device", "guarded": bool(problem.get("guarded")), "at": self.data.now().isoformat()}
        for old in sorted(problems, key=lambda k: problems[k]["at"])[:-PROBLEMS_KEPT]:
            del problems[old]
        self.data.changed()
        actions = [] if problem.get("guarded") else [{"action": FIX + pid, "title": wording.NUDGE_FIX}]
        actions.append({"action": HOW + pid, "title": wording.NUDGE_HOW})
        await self.push(f"console_problem_{pid}", wording.nudge_problem_title(problem), wording.nudge_problem(problem), actions=actions, stands=True)

    async def _cleared(self, event: Event) -> None:
        pid = str(event.data.get("id") or "")
        problem = self.state["problems"].pop(pid, None)
        if problem is None:
            return
        self.data.changed()
        told = f"console_problem_{pid}" not in self.state["held"]
        await self._take_back(f"console_problem_{pid}")
        if told:  # nobody heard it was gone: nobody needs to hear it's back
            await self.push(f"console_back_{pid}", wording.nudge_back_title(problem["name"]), wording.NUDGE_BACK)

    async def _tapped(self, event: Event) -> None:
        """A button on one of Console's pushes: one turn of the cloud agent, as the person who pressed it,
        and its answer back to the phones."""
        action = str(event.data.get("action") or "")
        fix = action.startswith(FIX)
        if not fix and not action.startswith(HOW):
            return
        pid = action[len(FIX if fix else HOW):]
        problem = self.state["problems"].get(pid)
        if problem is None:
            await self.push(f"console_answer_{pid}", wording.NUDGE_GONE_TITLE, wording.NUDGE_GONE, now=True)
            return
        fix = fix and not problem["guarded"]
        if self.data.cloud_state() not in ("ok", "near_limit"):
            await self.push(f"console_answer_{pid}", wording.nudge_answer_title(problem["name"], fix), wording.NUDGE_NO_AGENT, now=True)
            return
        from homeassistant.components import conversation  # noqa: PLC0415

        context = Context(user_id=event.context.user_id)
        stop = Stop()
        self.data.via[context.id], self.data.stops[context.id] = PATH_ASSIST, stop
        task = self.data.tasks.begin(FIX_TASK, context.user_id, stop)
        try:
            result = await conversation.async_converse(
                self.hass, wording.nudge_prompt(problem["name"], problem["kind"], fix), None, context, self.hass.config.language, agent_id="conversation.console"
            )
            answer = ((result.response.speech or {}).get("plain") or {}).get("speech") or wording.NUDGE_NO_ANSWER
        except Exception:  # noqa: BLE001 (the person pressed a button: they get an answer either way)
            _LOGGER.exception("Console: the turn behind a notification button failed")
            answer = wording.NUDGE_NO_ANSWER
        finally:
            self.data.via.pop(context.id, None)
            self.data.stops.pop(context.id, None)
            self.data.tasks.end(task)
        title = wording.nudge_answer_title(problem["name"], fix)
        await self._bell(f"console_answer_{pid}", title, answer)
        await self.push(f"console_answer_{pid}", title, answer, now=True, belled=True)

    # --- setting up this house -----------------------------------------------------------------------

    async def setup(self) -> dict[str, Any]:
        """How far this house has got, in counts and yes/no only: what the relay passes to the household's
        owner as the site's steps. Nothing about setting up is shown in the house itself: everyone who lives
        there would see it, and people who were invited are never asked to set anything up (owner, 2026-12-23)."""
        state = self.state
        if not state["claude"] and (self.data.summary()["by_agent"].get(OTHER_AGENTS) or 0) > 0:
            state["claude"] = True
            self.data.changed()
        welcome = await knows.onboarding(self.hass, self.data)
        digits = [int(c) for c in welcome["progress"].split(" of ")[0][-2:] if c.isdigit()] if " of " in welcome["progress"] else []
        site = self.data.data.get("site") or ""
        return {
            "welcome": welcome["state"],
            "stage": 4 if welcome["state"] == "finished" else (digits[-1] if digits else 0),
            "claude": bool(state["claude"]),
            "phones": len(self._phones()),
            "suggestions": self.data.suggestions.waiting(),
            "external_url": bool(site) and (self.hass.config.external_url or "").rstrip("/") == site,
        }

    async def point_home_at_the_site(self) -> bool:
        """Home Assistant's own outside address becomes Console's site, when it has none: that is the
        address the Home Assistant app uses away from home, and the one links in notifications open. One a
        household set themselves is left alone."""
        site = self.data.data.get("site")
        if not site or self.hass.config.external_url:
            return False
        await self.hass.config.async_update(external_url=site)
        return True
