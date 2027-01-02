"""The house's own history, kept on the box: what was turned on, off or set, when, and by whom.

Owner, 2027-01-02: "Let's keep history ourselves on the box. We should actually feel empowered to store user data on
the box." Home Assistant forgets after 10 days unless it's told otherwise, which is one or two of each weekday: too
few to know what a Friday evening here is like.

One record is 12 bytes: the second it happened, the thing, its new state, a value (how bright, or how warm), and who.
SLOTS of them are a circular buffer in one file (`.storage/console_house_history.ring`) that is as big on the first day
as in the tenth year, about 3 MB: over two years of a house that switches something 300 times a day. The names of
things and the ids of people are in a small table beside it. New records are written every SAVE_EVERY, and nothing else.

- **It never leaves the box.** Nothing here is sent to the site, to a model or into the month's summary. What reads it
  (today.py) says only things like "Usual for Fridays around now". It's in Home Assistant's own backups, like all of
  `.storage`.
- Only things exposed to Assist, and only the kinds in KEPT. No sensors, no cameras, nothing anybody says, and no
  movement through the house (that is Sunrise's, which keeps its own).
- Someone who is removed from the house is forgotten here: what was done stays, as nobody's. Erasing Console's data
  erases all of it.
- The first time, it starts with what Home Assistant still has. After that it asks Home Assistant only for what it
  missed: a power cut, or Console being away.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
import os
from pathlib import Path
import struct
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

KEPT = ("light", "switch", "fan", "input_boolean", "media_player", "scene", "cover", "lock", "climate")
# A state as its place in this list: only ever add at the end. Ones on their way somewhere ("opening") aren't kept.
STATES = ("other", "off", "on", "ran", "playing", "paused", "idle", "standby", "open", "closed", "locked", "unlocked",
          "jammed", "heat", "cool", "heat_cool", "auto", "dry", "fan_only")  # fmt: skip
PASSING = ("opening", "closing", "locking", "unlocking", "buffering")
DOWN = ("unavailable", "unknown")
USED = tuple(STATES.index(state) for state in ("on", "ran", "playing"))
SOMEBODY, ROUTINE, PEOPLE = 0, 1, 2  # who: a wall switch or not known, a routine, and from 2 on the people in the table

FILE = "console_house_history.ring"
ROW = struct.Struct("<IHBBHxx")  # when, thing, state, who, value
HEADER = struct.Struct("<4sHII")  # magic, bytes a record, records it can hold, records ever added
MAGIC = b"CHH1"
SLOTS = 262_144
THINGS_MOST = 4000
PEOPLE_MOST = 200
SAVE_EVERY = timedelta(minutes=5)
BACK = timedelta(days=366)  # how far back to ask Home Assistant the first time; it has what it has


@dataclass
class Uses:
    """What was turned on around one time of day, and how often anything was lately. Routines' doing isn't counted:
    what the house already does by itself needs no tap."""

    near: dict[str, set[date]] = field(default_factory=dict)
    often: Counter[str] = field(default_factory=Counter)
    since: date | None = None  # the first day this looks at


def near(when: datetime, at: datetime, minutes: int) -> bool:
    """The same time of day, give or take, across midnight too."""
    apart = abs((when.hour * 60 + when.minute) - (at.hour * 60 + at.minute))
    return min(apart, 1440 - apart) <= minutes


def what(before: State | None, state: State) -> tuple[int, int] | None:
    """What a change was, as a record keeps it. None when nothing was really switched: a restart, a device coming back,
    or something other than its state changing. A scene's state is when it last ran, so every new one is a run."""
    if before is None or state.state in DOWN or state.state in PASSING:
        return None
    if state.domain == "scene":
        return (STATES.index("ran"), 0) if before.state != state.state else None
    if before.state in DOWN:
        return None
    value = state.attributes.get("temperature" if state.domain == "climate" else "brightness")
    if before.state == state.state and (state.domain != "climate" or before.attributes.get("temperature") == value):
        return None
    code = STATES.index(state.state) if state.state in STATES else 0
    scaled = round(value * (10 if state.domain == "climate" else 1)) if isinstance(value, int | float) else 0
    return code, max(0, min(65535, scaled))


class HouseHistory:
    def __init__(self, hass: HomeAssistant, now: Callable[[], datetime]) -> None:
        self.hass = hass
        self._now = now
        self._path = Path(hass.config.path(".storage", FILE))
        self._store: Store[dict[str, Any]] = Store(hass, 1, "console_house_history", private=True)
        self._names_changed = False
        self._erased = 0  # when this was last erased: nothing from before then is read back in
        self._stop: list[Callable[[], None]] = []
        self._waiting: list[tuple[Any, ...]] | None = None  # what happens while the past is still being read
        self._empty()

    def _empty(self) -> None:
        self._buf = bytearray(SLOTS * ROW.size)
        self.total = self._saved = 0  # records ever added, and how many of them are on disk
        self.things: list[str] = []
        self.people: list[str] = []
        self._thing: dict[str, int] = {}
        self._person: dict[str, int] = {}

    # --- the circle -----------------------------------------------------------------------------

    def __len__(self) -> int:
        return min(self.total, SLOTS)

    def newest_first(self) -> Iterator[tuple[int, int, int, int, int]]:
        for i in range(self.total - 1, self.total - len(self) - 1, -1):
            yield ROW.unpack_from(self._buf, (i % SLOTS) * ROW.size)

    def _add(self, at: float, entity_id: str, code: int, who: int, value: int) -> None:
        index = self._thing.get(entity_id)
        if index is None:
            if len(self.things) >= THINGS_MOST:
                return
            index = self._thing[entity_id] = len(self.things)
            self.things.append(entity_id)
            self._names_changed = True
        ROW.pack_into(self._buf, (self.total % SLOTS) * ROW.size, int(at), index, code, who, value)
        self.total += 1

    def _who(self, state: State) -> int:
        user_id = state.context.user_id
        if not user_id:
            return ROUTINE if state.context.parent_id else SOMEBODY
        if user_id not in self._person:
            if len(self.people) >= PEOPLE_MOST:
                return SOMEBODY
            self._person[user_id] = len(self.people)
            self.people.append(user_id)
            self._names_changed = True
        return PEOPLE + self._person[user_id]

    # --- starting, stopping, saving -----------------------------------------------------------------

    async def async_load(self) -> None:
        names = await self._store.async_load() or {}
        self._erased = names.get("erased") or 0
        raw = await self.hass.async_add_executor_job(self._read_file)
        if raw is None or not names.get("things"):
            return  # one without the other says nothing: start again
        self._buf[:] = raw[HEADER.size :]
        self.total = self._saved = HEADER.unpack_from(raw)[3]
        self.things, self.people = list(names["things"]), list(names.get("people") or [])
        self._thing = {name: i for i, name in enumerate(self.things)}
        self._person = {name: i for i, name in enumerate(self.people) if name}

    def _read_file(self) -> bytes | None:
        try:
            raw = self._path.read_bytes()
            magic, size, slots, _total = HEADER.unpack_from(raw)
        except (OSError, struct.error):
            return None
        fits = (magic, size, slots, len(raw)) == (MAGIC, ROW.size, SLOTS, HEADER.size + SLOTS * ROW.size)
        return raw if fits else None

    @callback
    def start(self) -> None:
        self._waiting = []
        self._stop = [
            self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed),
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._renamed),
            async_track_time_interval(self.hass, self._save, SAVE_EVERY),
            async_at_started(self.hass, self._catch_up),
        ]

    async def stop(self) -> None:
        for stop in self._stop:
            stop()
        self._stop = []
        self._take_waiting()
        await self.save()

    async def _save(self, _now: datetime) -> None:
        await self.save()

    async def save(self) -> None:
        """Only what is new. The names first: a record means nothing without them."""
        if self._waiting is not None:
            return
        if self._names_changed:
            self._names_changed = False
            await self._save_names()
        total, new = self.total, self.total - self._saved
        if not new:
            return
        header = HEADER.pack(MAGIC, ROW.size, SLOTS, total)
        rows = []
        if new < SLOTS:
            places = ((i % SLOTS) * ROW.size for i in range(self._saved, total))
            rows = [(at, bytes(self._buf[at : at + ROW.size])) for at in places]
        whole = bytes(self._buf) if not rows or self._saved == 0 else None
        try:
            await self.hass.async_add_executor_job(self._write_file, header, rows, whole)
        except OSError:
            _LOGGER.warning("Console: the house's history couldn't be saved; it's tried again in a few minutes", exc_info=True)
            return
        self._saved = total

    async def _save_names(self) -> None:
        await self._store.async_save({"things": self.things, "people": self.people, "erased": self._erased})

    def _write_file(self, header: bytes, rows: list[tuple[int, bytes]], whole: bytes | None) -> None:
        if whole is not None:
            tmp = self._path.with_suffix(".tmp")
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
                file.write(header + whole)
            tmp.replace(self._path)
            return
        with self._path.open("r+b") as file:
            for at, row in rows:
                file.seek(HEADER.size + at)
                file.write(row)
            file.seek(0)  # last, so a power cut leaves the old count and at worst loses these
            file.write(header)

    async def async_erase(self) -> None:
        """Forget all of it (the data wipe). It starts again with what happens next, and not with Home Assistant's:
        all that stays is when it was erased."""
        self._empty()
        self._names_changed = False
        self._waiting = None
        self._erased = int(self._now().timestamp())
        await self._save_names()
        await self.hass.async_add_executor_job(lambda: self._path.unlink(missing_ok=True))

    async def forget(self, user_id: str) -> None:
        """Someone was removed from the house. What they did stays, as nobody's."""
        if user_id in self._person:
            self.people[self._person.pop(user_id)] = ""
            await self._save_names()

    # --- what happens -------------------------------------------------------------------------------

    def _ours(self, entity_id: str) -> bool:
        from homeassistant.components.homeassistant.exposed_entities import async_should_expose  # noqa: PLC0415

        entry = er.async_get(self.hass).async_get(entity_id)
        if entry and (entry.platform == DOMAIN or entry.entity_category is not None):
            return False
        try:
            return async_should_expose(self.hass, "conversation", entity_id)
        except KeyError:  # the exposure settings aren't loaded
            return False

    @callback
    def _changed(self, event: Event) -> None:
        entity_id, state = event.data["entity_id"], event.data.get("new_state")
        if state is None or entity_id.partition(".")[0] not in KEPT:
            return
        if (kept := what(event.data.get("old_state"), state)) is None or not self._ours(entity_id):
            return
        row = (state.last_updated.timestamp(), entity_id, kept[0], self._who(state), kept[1])
        if self._waiting is not None:
            self._waiting.append(row)
        else:
            self._add(*row)

    @callback
    def _renamed(self, event: Event) -> None:
        """The same thing under a new id keeps its past."""
        before, after = event.data.get("old_entity_id"), event.data.get("entity_id")
        if event.data.get("action") == "update" and before in self._thing and after not in self._thing:
            index = self._thing[after] = self._thing.pop(before)
            self.things[index] = after
            self._names_changed = True

    def _take_waiting(self) -> None:
        waiting, self._waiting = self._waiting or [], None
        for row in waiting:
            self._add(*row)

    async def _catch_up(self, _hass: HomeAssistant) -> None:
        """What happened before this was listening, from Home Assistant's own history: all it has the first time."""
        rows: list[tuple[Any, ...]] = []
        began = self._now()
        last = next(self.newest_first(), None)
        since = dt_util.utc_from_timestamp(last[0] + 1) if last else max(began - BACK, dt_util.utc_from_timestamp(self._erased))
        ids = [s.entity_id for s in self.hass.states.async_all(KEPT) if self._ours(s.entity_id)]
        try:
            if "recorder" in self.hass.config.components and ids:
                from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415

                found = await get_instance(self.hass).async_add_executor_job(
                    history.get_significant_states, self.hass, since, began, ids, None, True, False, False, True
                )
                for eid, states in found.items():
                    before: State | None = None
                    for state in states:
                        if isinstance(state, State):
                            if state.last_changed > since and (kept := what(before, state)):
                                rows.append((state.last_changed.timestamp(), eid, kept[0], SOMEBODY, kept[1]))
                            before = state
        except Exception:  # noqa: BLE001 (without a past it starts from now)
            _LOGGER.warning("Console: Home Assistant's history couldn't be read, so the house's history starts from now", exc_info=True)
        if self._waiting is None:
            return  # erased or stopped meanwhile
        heard = {(int(row[0]), row[1]) for row in self._waiting}
        for row in sorted(rows):
            if (int(row[0]), row[1]) not in heard:
                self._add(*row)
        self._take_waiting()

    # --- what it's for --------------------------------------------------------------------------------

    def uses(self, at: datetime, minutes: int, days: int, lately: int) -> Uses:
        """What people turned on around this time of day in the last `days`, before today, and how often each thing was
        turned on in the last `lately` days. Reads only as far back as that."""
        found = Uses()
        today = at.date()
        cutoff, recent = today - timedelta(days=days), today - timedelta(days=lately)
        for when, thing, state, who, _value in self.newest_first():
            local = dt_util.as_local(dt_util.utc_from_timestamp(when))
            day = local.date()
            if day < cutoff:
                break
            found.since = min(found.since or day, day)
            if state not in USED or who == ROUTINE or thing >= len(self.things):
                continue
            entity_id = self.things[thing]
            if day >= recent:
                found.often[entity_id] += 1
            if day < today and near(local, at, minutes):
                found.near.setdefault(entity_id, set()).add(day)
        return found
