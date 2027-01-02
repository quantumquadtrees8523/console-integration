"""What the main screen puts forward right now: a few cards for things in this house, and the day's tip.

Owner, 2027-01-01: "a select number of recommended cards, for example: lights or devices that would be relevant
given the day and time and date and in the future other input signals", and "a console tip of the day that gives
people a new way to use console daily".

Every thing that could be a card is scored by each of SIGNALS, and the CARDS with the most points are shown, each with
the strongest reason in a few words. A signal is one function: what it knows about the moment (Now) and a thing (Card)
in, points and a reason out, or None when it has nothing to say. Another input (weather, a calendar, who is home) is
another function in that list, and what it needs to know is another field of Now.

Made on this box with no AI, from what Home Assistant's recorder already keeps, so it costs nothing and nothing leaves
the house. Nothing of it is stored. Only things exposed to Assist are shown, and never a lock, alarm, garage door or
heating: a card is one tap, with no question asked (suggestions.py has the same rule).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.core import Context, HomeAssistant, State
from homeassistant.util import dt as dt_util

from . import adapters, wording
from .suggestions import DOWN, SWITCHED, Refused

_LOGGER = logging.getLogger(__name__)

DOMAINS = (*SWITCHED, "media_player", "scene")
CARDS = 4
PER_KIND = 3  # of the CARDS, at most this many of one kind while there are others
HISTORY_DAYS = 28  # or as far back as the recorder goes (10 days, unless the house changed it)
HISTORY_FOR = timedelta(hours=1)
HISTORY_WAIT_S = 3
AROUND = 60  # minutes either side of now that count as "around now"
SEEN_MIN = 2  # a habit is on at least this many days
LATE = (23, 5)  # from, until: what's still on is worth a look
TURNED_ON = ("on", "playing")


@dataclass
class Card:
    id: str
    kind: str  # light, switch, fan, input_boolean, media_player or scene
    name: str
    ids: list[str]
    on: bool


@dataclass
class Now:
    at: datetime  # the house's own time
    dark: bool
    used: dict[str, list[datetime]] = field(default_factory=dict)  # when each thing was turned on, in the house's own time
    since: date | None = None  # the first day `used` knows about


Signal = Callable[[Card, Now], "tuple[float, str] | None"]


def _near(when: datetime, at: datetime) -> bool:
    apart = abs((when.hour * 60 + when.minute) - (at.hour * 60 + at.minute))
    return min(apart, 1440 - apart) <= AROUND


def habit(card: Card, now: Now) -> tuple[float, str] | None:
    """Turned on around this time of day, on days like this one: this weekday, else weekdays or weekends."""
    if now.since is None:
        return None
    today = now.at.date()
    days = {when.date() for eid in card.ids for when in now.used.get(eid, []) if when.date() < today and _near(when, now.at)}
    past = [now.since + timedelta(days=n) for n in range((today - now.since).days)]
    same = [day for day in past if day.weekday() == today.weekday()]
    alike = [day for day in past if (day.weekday() > 4) == (today.weekday() > 4)]
    best: tuple[float, str] | None = None
    for group, why in ((alike, wording.card_usual(today.weekday() > 4)), (same, wording.card_usual_day(today.weekday()))):
        hits = len(days.intersection(group))
        if hits < SEEN_MIN:
            continue
        points = 100 * hits / len(group)
        if points >= 30 and (best is None or points > best[0]):
            best = (points, why)
    return best


def on_now(card: Card, now: Now) -> tuple[float, str] | None:
    if not card.on:
        return None
    late = now.at.hour >= LATE[0] or now.at.hour < LATE[1]
    return (70, wording.CARD_STILL_ON) if late else (35, wording.CARD_ON)


def dark(card: Card, now: Now) -> tuple[float, str] | None:
    """The sun is down, which the date decides as much as the hour."""
    return (15, wording.CARD_DARK) if card.kind == "light" and now.dark and not card.on else None


def often(card: Card, now: Now) -> tuple[float, str] | None:
    times = sum(len(now.used.get(eid, [])) for eid in card.ids)
    return (min(times, 20) / 2, wording.CARD_OFTEN) if times >= 3 else None


SIGNALS: tuple[Signal, ...] = (habit, on_now, dark, often)


def choose(cards: list[Card], now: Now, count: int = CARDS) -> list[tuple[Card, str]]:
    """The `count` most worth showing, best first, each with its strongest reason. A light is always worth a place
    nothing else takes; anything else needs a reason."""
    scored = []
    for card in cards:
        said = [got for signal in SIGNALS if (got := signal(card, now))]
        if said or card.kind == "light":
            scored.append((sum(points for points, _ in said), card, max(said)[1] if said else ""))
    scored.sort(key=lambda row: (-row[0], row[1].name.lower(), row[1].id))
    chosen: list[tuple[float, Card, str]] = []
    for limit in (PER_KIND, count):
        for row in scored:
            if len(chosen) < count and row not in chosen and sum(1 for c in chosen if c[1].kind == row[1].kind) < limit:
                chosen.append(row)
    return [(card, why) for _, card, why in sorted(chosen, key=scored.index)]


def tip(day: date, has: set[str]) -> dict[str, str]:
    """The day's tip: the next one each day, of those this house and person can use, and round again after the last."""
    fits = [t for t in wording.TIPS if set(t.get("needs", ())) <= has]
    chosen = fits[day.toordinal() % len(fits)]
    return {"text": chosen["text"], "say": chosen.get("say", "")}


class Today:
    def __init__(self, hass: HomeAssistant, data) -> None:
        self.hass = hass
        self.data = data
        self._used: dict[str, list[datetime]] = {}
        self._since: date | None = None
        self._read_at: datetime | None = None
        self._task: asyncio.Task | None = None

    async def _read(self, ids: list[str]) -> None:
        """When each thing was turned on, from the recorder. None running, or nothing in it: cards go by what's on."""
        used: dict[str, list[datetime]] = {}
        first: datetime | None = None
        try:
            if "recorder" in self.hass.config.components and ids:
                from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415

                start = dt_util.utcnow() - timedelta(days=HISTORY_DAYS)
                rows = await get_instance(self.hass).async_add_executor_job(
                    history.get_significant_states, self.hass, start, None, ids, None, False, False, False, True
                )
                for eid, states in rows.items():
                    before: State | None = None
                    for state in states:
                        if not isinstance(state, State):
                            continue
                        first = min(first or state.last_changed, state.last_changed)
                        if turned_on(before, state):
                            used.setdefault(eid, []).append(dt_util.as_local(state.last_changed))
                        before = state
        except Exception:  # noqa: BLE001 (the main screen never waits on, or fails for, its history)
            _LOGGER.debug("Console: no history for the cards", exc_info=True)
        self._used, self._since = used, dt_util.as_local(first).date() if first else None
        self._read_at = self.data.now()

    async def _refresh(self, ids: list[str]) -> None:
        """Read at most once an hour, and never for longer than HISTORY_WAIT_S: a slow read is there next time."""
        if self._read_at is not None and self.data.now() - self._read_at < HISTORY_FOR:
            return
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_task(self._read(ids), "console cards history")
        try:
            await asyncio.wait_for(asyncio.shield(self._task), HISTORY_WAIT_S)
        except TimeoutError:
            pass

    def _cards(self, things: list[dict[str, Any]]) -> list[Card]:
        """Everything that could be a card: a room's lights together, and each other thing by itself."""
        rooms: dict[str, list[dict[str, Any]]] = {}
        cards = []
        for thing in things:
            if adapters.role(self.hass, thing["id"]) == "more":
                continue  # the small print of a device, like its status light
            if thing["domain"] == "light" and thing["area_id"]:
                rooms.setdefault(thing["area_id"], []).append(thing)
                continue
            if thing["domain"] == "media_player" and thing["state"] not in ("playing", "paused"):
                continue  # nothing a tap could go on with
            cards.append(Card(thing["id"], thing["domain"], thing["name"], [thing["id"]], thing["state"] in TURNED_ON))
        for area_id, lights in rooms.items():
            name = wording.card_room(lights[0]["area"]) if len(lights) > 1 else lights[0]["name"]
            cards.append(Card(f"area:{area_id}", "light", name, [t["id"] for t in lights], any(t["on"] for t in lights)))
        return cards

    async def press(self, card_id: str, user_id: str) -> None:
        """A tap on a card, as that person: off when any of it is on, else on. What the house rules keep from them was
        never a card of theirs, and is asked again here (kept.py)."""
        card = next((c for c in self._cards(await self.data.suggestions.things_for(user_id, DOMAINS)) if c.id == card_id), None)
        if card is None:
            raise Refused(wording.CARD_GONE)
        action = "media_play_pause" if card.kind == "media_player" else "turn_off" if card.on else "turn_on"
        await self.hass.services.async_call(card.kind, action, {"entity_id": card.ids}, blocking=True, context=Context(user_id=user_id))

    async def listing(self, *, admin: bool, agent: bool, user_id: str | None) -> dict[str, Any]:
        """The cards and the tip for this person, now. `agent`: the cloud agent can be asked things."""
        suggestions = self.data.suggestions
        things = await suggestions.things_for(user_id, DOMAINS)
        await self._refresh([t["id"] for t in suggestions.things(DOMAINS)])
        at = dt_util.as_local(self.data.now())
        sun = self.hass.states.get("sun.sun")
        now = Now(at, sun is not None and sun.state == "below_horizon", self._used, self._since)
        has = {t["domain"] for t in things} | ({"admin"} if admin else set()) | ({"agent"} if agent else set())
        if not self.data.logins.is_guest(user_id):
            has.add("lives here")
        return {
            "cards": [{"id": c.id, "kind": c.kind, "name": c.name, "ids": c.ids, "why": why} for c, why in choose(self._cards(things), now)],
            "tip": tip(at.date(), has),
        }


def turned_on(before: State | None, state: State) -> bool:
    """Really turned on just then: not a restart, a device coming back, or only its brightness changing. A scene's
    state is when it last ran, so every new one is a use."""
    if before is None or before.state == state.state or state.state in DOWN:
        return False
    if state.domain == "scene":
        return True
    return state.state in TURNED_ON and before.state not in DOWN and before.state not in TURNED_ON
