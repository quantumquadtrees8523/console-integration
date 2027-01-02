"""What the main screen puts forward right now: a few cards for things in this house, and the day's tip.

Owner, 2027-01-01: "a select number of recommended cards, for example: lights or devices that would be relevant
given the day and time and date and in the future other input signals", and "a console tip of the day that gives
people a new way to use console daily".

Every thing that could be a card is scored by each of SIGNALS, and the CARDS with the most points are shown, each with
the strongest reason in a few words. A signal is one function: what it knows about the moment (Now) and a thing (Card)
in, points and a reason out, or None when it has nothing to say. Another input (weather, a calendar, who is home) is
another function in that list, and what it needs to know is another field of Now.

Made on this box with no AI, from the house's own history (house_history.py), so it costs nothing and nothing leaves
the house. Only things exposed to Assist are shown, and never a lock, alarm, garage door or
heating: a card is one tap, with no question asked (suggestions.py has the same rule).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util

from . import adapters, wording
from .house_history import Uses
from .suggestions import SWITCHED, Refused

DOMAINS = (*SWITCHED, "media_player", "scene")
CARDS = 4
PER_KIND = 3  # of the CARDS, at most this many of one kind while there are others
HABIT_DAYS = 56  # eight of each weekday: enough to see a habit, and soon enough over an old one
OFTEN_DAYS = 28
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
    uses: Uses = field(default_factory=Uses)  # what was turned on around this time of day, and how often lately


Signal = Callable[[Card, Now], "tuple[float, str] | None"]


def habit(card: Card, now: Now) -> tuple[float, str] | None:
    """Turned on around this time of day, on days like this one: this weekday, else weekdays or weekends."""
    if now.uses.since is None:
        return None
    today = now.at.date()
    days = set().union(*(now.uses.near.get(eid, ()) for eid in card.ids))
    past = [now.uses.since + timedelta(days=n) for n in range((today - now.uses.since).days)]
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
    times = sum(now.uses.often[eid] for eid in card.ids)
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
        things = await self.data.suggestions.things_for(user_id, DOMAINS)
        at = dt_util.as_local(self.data.now())
        uses = await self.hass.async_add_executor_job(self.data.house_history.uses, at, AROUND, HABIT_DAYS, OFTEN_DAYS)
        sun = self.hass.states.get("sun.sun")
        now = Now(at, sun is not None and sun.state == "below_horizon", uses)
        has = {t["domain"] for t in things} | ({"admin"} if admin else set()) | ({"agent"} if agent else set())
        if not self.data.logins.is_guest(user_id):
            has.add("lives here")
        return {
            "cards": [{"id": c.id, "kind": c.kind, "name": c.name, "ids": c.ids, "why": why} for c, why in choose(self._cards(things), now)],
            "tip": tip(at.date(), has),
        }

