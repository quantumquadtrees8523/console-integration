"""Updates this house is asked about before anything is installed (console-home protocol/releases.md, "The
household's yes"). Owner, 2027-01-01: "can we make it a two handshake where the user gets the final say on
whether it gets loaded?"

Two things can be waiting, at most one of each:

- "release": a tested set of Console, Sunrise and the hub that Console's operator released. The hub installs it,
  and only after it has read the answer here itself (`for_hub`).
- "store": what HACS or the Marketplace has waiting, when the operator pressed Update. Console installs it
  (updates.py), and only the versions that were asked about.

An answer is now, tonight or no, and it is for that offer alone. Only an administrator can give one,
in Console's site too, where the owner comes with the hub's sign-in (owner, 2027-01-01: "chrome should let me update").
In support mode Console's operator can be in the house with that same sign-in, so while it's on, an answer that
comes with it is refused.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change

from . import updates, wording
from .const import VERSION

_LOGGER = logging.getLogger(__name__)

RELEASE, STORE = "release", "store"
NOW, TONIGHT, NO = "now", "tonight", "no"
ANSWERS = (NOW, TONIGHT, NO)
PIECES = ("console", "sunrise", "hub")
TAG = "console_update_offer"
LINK = "/console"
NIGHT = (3, 10)  # when "tonight" comes for what Console installs itself; the hub's releases go in from 3:00 to 5:00
MOST_NOTES = 2000
MOST_ROWS = 50


class NotAnOffer(ValueError):
    """What the relay sent can't be offered."""


def _number(version: Any) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in str(version).removeprefix("v").split("."))
    except ValueError:
        return ()


class Offers:
    def __init__(self, hass: HomeAssistant, data) -> None:
        self.hass = hass
        self.data = data
        self._stop = None

    @property
    def state(self) -> dict[str, Any]:
        return self.data.data.setdefault("offers", {RELEASE: None, STORE: None})

    @callback
    def start(self) -> None:
        self._stop = async_track_time_change(self.hass, self._tonight, hour=NIGHT[0], minute=NIGHT[1], second=0)

    @callback
    def stop(self) -> None:
        if self._stop:
            self._stop()
            self._stop = None

    # --- being asked ------------------------------------------------------------------------------------

    async def release(self, body: dict[str, Any]) -> None:
        """The relay offers a release, or takes its offer back (`release` is null)."""
        number = body.get("release")
        if number is None:
            await self._close(RELEASE)
            return
        versions = body.get("versions")
        if type(number) is not int or not isinstance(versions, dict) or not versions or set(versions) - set(PIECES):
            raise NotAnOffer("An offer has a release number and versions of console, sunrise and hub.")
        if not all(isinstance(v, str) and len(_number(v)) == 3 for v in versions.values()):
            raise NotAnOffer("A version looks like 1.2.3.")
        had = self.state[RELEASE]
        if had and had["release"] == number and had["versions"] == versions and body.get("again") is not True:
            return
        behind = [name for name in PIECES if name in (body.get("behind") or [])]
        await self._ask(RELEASE, {"release": number, "versions": dict(versions), "behind": behind,
                                  "notes": str(body.get("notes") or "").strip()[:MOST_NOTES]})

    async def store(self) -> dict[str, Any]:
        """The operator pressed Update: ask about what the store has waiting. Installs nothing."""
        unchecked = await updates.refresh(self.hass)
        rows = [{"id": r["id"], "name": str(r["name"]), "from": r["version"], "to": r["latest"]}
                for r in updates.hacs_updates(self.hass) if r["waiting"]][:MOST_ROWS]
        if rows:
            await self._ask(STORE, {"rows": rows})
        else:
            await self._close(STORE)
        return {"ok": True, "asked": True, "waiting": [{k: r[k] for k in ("name", "from", "to")} for r in rows],
                "updated": [], "failed": [], "unchecked": unchecked, "restarting": False,
                "up_to_date": [r["name"] for r in updates.hacs_updates(self.hass) if not r["waiting"]]}

    async def _ask(self, kind: str, offer: dict[str, Any]) -> None:
        self.state[kind] = offer | {"asked_at": self.data.now().isoformat(), "answer": None, "answered_at": None}
        self.data.support.log(wording.update_offered(self._rows(kind, self.state[kind])))
        await self.data.async_save_now()
        await self.data.nudges.manage(TAG, wording.UPDATE_OFFER_TITLE, wording.UPDATE_OFFER, LINK)

    async def _close(self, kind: str) -> None:
        if self.state[kind] is None:
            return
        self.state[kind] = None
        await self.data.async_save_now()
        await self._settle_notices()

    async def _settle_notices(self) -> None:
        """The notification goes once nothing is left to answer."""
        if not any(offer and offer["answer"] is None for offer in self.state.values()):
            await self.data.nudges.unmanage(TAG)

    # --- answering --------------------------------------------------------------------------------------

    async def answer(self, kind: str, asked_at: str, answer: str, by: str) -> bool:
        """Keep what an administrator said. False when that offer isn't there any more. `asked_at` is the offer
        they were looking at: a yes never lands on one that came in meanwhile."""
        offer = self.state.get(kind)
        if offer is None or offer["asked_at"] != asked_at or answer not in ANSWERS:
            return False
        offer |= {"answer": answer, "answered_at": self.data.now().isoformat()}
        self.data.support.log(wording.update_answered(by, answer))
        await self.data.async_save_now()
        await self._settle_notices()
        if kind == STORE and answer == NOW:
            self.hass.async_create_task(self._install(by), "console: the update this house said yes to")
        return True

    async def _tonight(self, _now: datetime | None = None) -> None:
        offer = self.state[STORE]
        if offer and offer["answer"] == TONIGHT and self.data.switch("updates"):
            await self._install(wording.UPDATE_TONIGHT_BY)

    async def _install(self, by: str) -> None:
        offer = self.state[STORE]
        if offer is None:
            return
        self.state[STORE] = None  # one yes, one run
        only = {row["id"]: row["to"] for row in offer["rows"]}
        await updates.update_all(self.hass, self.data, by, only=only)
        await self.data.async_save_now()

    # --- what others read -------------------------------------------------------------------------------

    def for_hub(self) -> dict[str, Any] | None:
        """The release offer and its answer, for the hub to check before it installs. Never who answered."""
        offer = self.state[RELEASE]
        return offer and {k: offer[k] for k in ("release", "versions", "asked_at", "answer", "answered_at")}

    def _rows(self, kind: str, offer: dict[str, Any]) -> list[dict[str, Any]]:
        if kind == STORE:
            waiting = {r["id"]: r["latest"] for r in updates.hacs_updates(self.hass) if r["waiting"]}
            return [{k: r[k] for k in ("name", "from", "to")} for r in offer["rows"] if waiting.get(r["id"]) == r["to"]]
        sunrise = self.hass.data.get("integrations", {}).get("sunrise")
        here = {"console": VERSION, "sunrise": str(sunrise.version) if sunrise and sunrise.version else None, "hub": None}
        return [{"name": wording.UPDATE_PIECES[name], "from": here[name], "to": offer["versions"][name]}
                for name in offer["behind"]
                if name in offer["versions"] and (here[name] is None or _number(here[name]) < _number(offer["versions"][name]))]

    def shown(self) -> list[dict[str, Any]]:
        """What Console settings draws. An offer with nothing left in it isn't shown."""
        out = []
        for kind, offer in self.state.items():
            if offer and (rows := self._rows(kind, offer)):
                out.append({"kind": kind, "rows": rows, "notes": offer.get("notes", ""), "asked_at": offer["asked_at"],
                            "answer": offer["answer"]})
        return out
