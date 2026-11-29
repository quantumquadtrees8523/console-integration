"""Support mode: the household lets Console's operator open this house for a while.

Off unless someone in the household turns it on (here, or at Console's site). It turns itself off
after seven days. While it's on there's a notification in Home Assistant and a banner on the chat card
and the Console page, and each time the operator opens or closes the house a line goes in the log the
household can read, and so does what the operator did in between, as the relay reports it (`did`, CON-64):
the pages opened, the actions run and the settings changed, by name, never what was in them.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

from . import wording
from .const import SUPPORT_DAYS

NOTIFICATION = "console_support"
LOG_KEPT = 500  # a session can bring up to 200 lines of what was done
DID_KINDS = ("page", "action", "change")
WHAT_MAX = 200
SUPPORT_USER = "console support"  # the Home Assistant user the hub signs support sessions in as (hub 0.10.0)


class Support:
    def __init__(self, hass: HomeAssistant, data) -> None:
        self.hass = hass
        self.data = data
        self._stop = None

    @property
    def state(self) -> dict:
        return self.data.data["support"]

    @callback
    def start(self) -> None:
        self.check()
        self._stop = async_track_time_interval(self.hass, lambda _now: self.check(), timedelta(minutes=10))

    @callback
    def stop(self) -> None:
        if self._stop:
            self._stop()

    @callback
    def log(self, what: str, at: str | None = None) -> None:
        self.state["log"] = (self.state.get("log") or [])[-(LOG_KEPT - 1) :] + [
            {"at": at or self.data.now().isoformat(), "what": what}
        ]
        self.data.changed()

    @callback
    def did(self, lines: list) -> int:
        """What the operator did, as the relay reports it: each line in words, at when it was first done. Taken even
        after support mode was turned off (a session's last lines). Returns how many lines were kept."""
        kept = 0
        for line in lines[:200] if isinstance(lines, list) else []:
            if not isinstance(line, dict) or line.get("kind") not in DID_KINDS or not isinstance(line.get("what"), str):
                continue
            what = " ".join(line["what"].split())[:WHAT_MAX]
            if not what:
                continue
            if line["kind"] == "change" and what == "more not listed":
                said = wording.SUPPORT_DID_MORE
            else:
                said = wording.SUPPORT_DID[line["kind"]].format(what=what)
            times = line.get("times")
            if isinstance(times, int) and not isinstance(times, bool) and times > 1:
                said += wording.SUPPORT_DID_TIMES.format(times=times)
            self.log(said, _when(line.get("at")) or self.data.now().isoformat())
            kept += 1
        return kept

    def as_support(self) -> bool:
        """Whether this house has the Console support account the hub signs support sessions in with."""
        users = getattr(getattr(self.hass.auth, "_store", None), "_users", None) or {}  # noqa: SLF001 (Home Assistant has no sync lookup)
        return any(u.name and u.name.strip().casefold() == SUPPORT_USER and u.is_active for u in users.values())

    def on(self) -> bool:
        return bool(self.state.get("on")) and bool(self.state.get("until")) and (
            datetime.fromisoformat(self.state["until"]) > self.data.now()
        )

    @callback
    def check(self) -> None:
        """Turn support mode off once its seven days are up."""
        if self.state.get("on") and not self.on():
            self.state.update(on=False, until=None)
            self.log(wording.SUPPORT_EXPIRED)
            self._notify(False)

    @callback
    def set(self, on: bool, by: str) -> dict:
        if on:
            until = (self.data.now().astimezone(UTC) + timedelta(days=SUPPORT_DAYS)).isoformat()
            self.state.update(on=True, until=until)
            self.log(f"Turned on by {by}. It turns itself off in {SUPPORT_DAYS} days.")
        else:
            was = bool(self.state.get("on"))
            self.state.update(on=False, until=None)
            if was:
                self.log(f"Turned off by {by}.")
        self._notify(on)
        self.data.changed()
        return {"on": self.on(), "until": self.state.get("until")}

    def _notify(self, on: bool) -> None:
        if on:
            until = datetime.fromisoformat(self.state["until"])
            self.hass.async_create_task(
                self.hass.services.async_call(
                    "persistent_notification",
                    "create",
                    {"notification_id": NOTIFICATION, "title": wording.SUPPORT_TITLE, "message": wording.support_on(until)},
                )
            )
        else:
            self.hass.async_create_task(
                self.hass.services.async_call("persistent_notification", "dismiss", {"notification_id": NOTIFICATION})
            )


def _when(at) -> str | None:
    """A line's time as UTC ISO 8601, or None when it isn't one."""
    try:
        when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).astimezone(UTC).isoformat()
