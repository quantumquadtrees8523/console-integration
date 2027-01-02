"""What Console keeps on the box: the inference key the relay handed it, the plan, this month's spend
and counts, learned sentences, and support mode. One file, .storage/console, readable by root only like
Home Assistant's other stores. Nothing here is a message: counts and labels only."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from contextvars import ContextVar
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.storage import Store

from . import metrics, wording
from .overlap import Overlaps
from .stop import Stop
from .tasks import Tasks
from .timings import CLOCK
from .const import (
    CATEGORIES,
    DEFAULT_PLAN,
    MONTHS_KEPT,
    OPENROUTER_URL,
    ROUTES,
    STOP_AT,
    STORAGE_KEY,
    STORAGE_VERSION,
    WARN_AT,
)


# Where the request being answered came from, for the length of one turn (conversation.py sets it).
PATH: ContextVar[str | None] = ContextVar("console_path", default=None)
# When that turn started (time.monotonic), so its length can be counted in a band (metrics.py).
STARTED: ContextVar[float | None] = ContextVar("console_started", default=None)
# The Home Assistant account that asked, when there is one: only to count people and their requests, by number (metrics.py).
ASKER: ContextVar[str | None] = ContextVar("console_asker", default=None)
CHAT: ContextVar[str | None] = ContextVar("console_chat_id", default=None)  # the chat a request is in, for a tool that asks something back


OPERATORS = ("cloud", "ai")  # the off switches the operator's own (`turned_off`) stands above
HUB_ASKS_S = 180  # the hub asks every few seconds whether to stay connected: silent for this long, it's another kind of hub
HANDED = ("vault", "search", "adapters", "phone")  # tokens for Console's site, each for one thing only (protocol/tunnel.md)


class TurnedOff(ServiceValidationError):
    """Someone here tried to change what Console's operator has turned off. Nothing changed."""

    def __init__(self) -> None:
        super().__init__(wording.OPERATOR_SWITCH)


def period_of(now: datetime) -> str:
    """The month a turn counts toward. OpenRouter's monthly limits reset at 00:00 UTC on the 1st."""
    return now.astimezone(UTC).strftime("%Y-%m")


def next_reset(now: datetime) -> datetime:
    now = now.astimezone(UTC)
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return datetime(year, month, 1, tzinfo=UTC)


def _empty_month() -> dict[str, Any]:
    return {
        "turns": 0,
        "ok": 0,
        "failed": 0,
        "spend_usd": 0.0,
        "by_route": dict.fromkeys(ROUTES, 0),
        "by_category": dict.fromkeys(CATEGORIES, 0),
        "by_agent": {},
        "by_path": {},  # path -> {"turns", "spend_usd"}: shown on the Plan tab, not sent to the relay
        "by_model": {},  # model -> {"calls", "spend_usd"}: shown under AI features, not sent to the relay
    }


def _fresh() -> dict[str, Any]:
    return {
        "inference": None,  # {"base_url", "key", "expires_at"}: handed over by the relay
        "own_key": None,  # inference.py: which of the house's keys (vault.py) is its own OpenRouter key. Never the key itself
        "plan": dict(DEFAULT_PLAN),
        "relay_spend": None,  # {"period", "usd"}: what OpenRouter had counted when the relay last looked
        "limit_hit": None,  # the period in which OpenRouter refused the key for being spent
        "months": {},
        "learned": [],
        "phrases": {},
        "support": {"on": False, "until": None, "log": []},
        "onboarding": {"offered": False, "done": False, "by": None, "name": "", "stage": 0, "at": None},
        "dashboard": {},
        "made": {},  # dashboards made through the agent's `dashboard` tool, by url path
        "linked_at": None,
        # the off switches (cloud access, AI), updates from Console's site, usage details and sharing how requests go
        # (harness.py): on unless the household turns one off
        "switches": {"cloud": True, "ai": True, "updates": True, "metrics": True, "traces": True},
        # The operator's own switch for this house, "on" or "off", as the relay last said it (`operator_says`). Never the household's.
        "operator_access": "on",
        "site": None,  # the relay's address for this household, as the relay last gave it
        "site_sign_in": None,  # the id of the Home Assistant sign-in the relay's hub uses: never the key itself (devices.py)
        "offers": {"release": None, "store": None},  # offers.py: updates this house is asked about, and its answers
        "unlinked": False,  # the household erased its data here: the relay is refused until they reconnect
        # What kind of thing each request was (topics.py), by month, not yet sent; and the batch being
        # sent, kept unchanged until the relay says it was counted.
        "topics": {"pending": {}, "sending": None},
        # suggestions.py
        "suggestions": {"on": True, "chosen": False, "items": [], "home": {}, "rest": {}, "never": [], "kept": [], "last_run": None,
                        "counts": {}, "heard": []},
        "style": {"on": True, "last_run": None},  # style.py
        "extras": {},  # extras.py: add-ons fetched since the last start, the Marketplace's id -> domain
        "features": {},  # features.py: the AI features switched away from their defaults
        "preferences": {},  # preferences.py: how hard Console thinks, when someone here changed it
        "picks": {},  # preferences.py: the model and thinking each administrator last picked in the chat
        "harness": "box",  # harness.py: where the agent's loop runs, "box" or "cloud": the operator's choice, said in the handover
        "agent": None,  # harness.py: what opens a request's turn at the relay when it's "cloud", handed over like the key
        "browser": None,  # browse.py: what opens a web browser at Console's site, handed over like the key
        "browser_people": {},  # user id -> True: whose website sign-ins may be saved, until they're erased
        "browser_owed": [],  # user ids whose saved sign-ins are still to be erased
        # Handed over like the browser's: what lets this box keep its sealed vault at Console's site (vault.py), search the
        # web through it (search.py) and fetch adapters from it (adapters.py). Each {"token", "expires_at"}, or None.
        "vault": None,
        "search": None,
        "adapters": None,
        # phone.py: the house's own phone. This one has its "address" beside the token: the box talks to the phone itself.
        "phone": None,
        "metrics": metrics.fresh(),  # metrics.py: counts by day of what was used, from fixed lists only
    }


class ConsoleData:
    """The store, loaded once, saved a moment after each change."""

    def __init__(self, hass: HomeAssistant, now: Callable[[], datetime] | None = None) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY, private=True)
        self.data: dict[str, Any] = _fresh()
        self.now = now or (lambda: datetime.now(UTC))
        self._listeners: list[Callable[[], None]] = []
        self.site_seen: tuple[float, bool] = (float("-inf"), False)  # inference.py: when Console's site was last looked for, and whether it was there
        self._hub_asked: float | None = None  # when the hub last asked AccessView, on the monotonic clock
        # While a chat turn runs: where to send its trail, the turn itself (for a card that opens the chat
        # meanwhile), and the thread's earlier messages for a model starting fresh. By the turn's context id,
        # because a chat can have several at once. Held in memory for the length of the turn only.
        self.streams: dict[str, Callable[[dict[str, Any]], None]] = {}
        self.live: dict[str, list[Any]] = {}  # thread id -> its trail.LiveTurns, in the order they were asked
        self.overlaps = Overlaps()
        self.tasks = Tasks(self)  # what agents are doing outside a chat
        self.sounds: OrderedDict[tuple[str, str], bytes] = OrderedDict()  # the latest short replies, as sound (voice.py)
        self.stops: dict[str, Stop] = {}  # context id -> its Stop, while a request that has one is running
        self.earlier: dict[str, list[dict[str, Any]]] = {}
        # Requests whose path the caller knows (the chat card, the suggestions run), by context id, for one turn.
        self.via: dict[str, str] = {}

    def ended(self, thread_id: str, live: Any) -> None:
        """One of a chat's running turns is over."""
        self.live[thread_id] = [other for other in self.live.get(thread_id, []) if other is not live]
        if not self.live[thread_id]:
            del self.live[thread_id]

    async def async_load(self) -> None:
        stored = await self._store.async_load()
        if stored:
            self.data = _fresh() | stored

    @callback
    def changed(self) -> None:
        self._store.async_delay_save(lambda: self.data, 2)
        self._tell()

    @callback
    def _tell(self) -> None:
        for listener in list(self._listeners):
            listener()

    async def async_save_now(self) -> None:
        await self._store.async_save(self.data)

    @callback
    def listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    async def async_erase(self) -> None:
        """Forget everything Console keeps (the wipe's first level). The kill switches and the AI
        features stay as they were: erasing data must never turn AI, or a use of it, back on."""
        switches = dict(self.data.get("switches") or {})
        features = dict(self.data.get("features") or {})
        style_on = bool((self.data.get("style") or {}).get("on", True))
        operator = self.data.get("operator_access", "on")  # the operator's word, which nothing done here lifts
        suggested = {k: v for k, v in (self.data.get("suggestions") or {}).items() if k in ("on", "chosen")}
        self.sounds.clear()
        self.data = _fresh()
        self.data["switches"].update(switches)
        self.data["operator_access"] = operator
        self.data["features"] = features
        self.data["style"]["on"] = style_on
        self.data["suggestions"].update(suggested)  # turned off by someone here: still off, still their choice
        await self._store.async_remove()
        if self.turned_off:
            await self.async_save_now()  # kept through a restart in the next moment too
        self._tell()

    # --- this month -------------------------------------------------------------------------------

    @property
    def period(self) -> str:
        return period_of(self.now())

    def month(self, period: str | None = None) -> dict[str, Any]:
        period = period or self.period
        months = self.data["months"]
        if period not in months:
            months[period] = _empty_month()
            for old in sorted(months)[:-MONTHS_KEPT]:
                del months[old]
        return months[period]

    @property
    def plan(self) -> dict[str, Any]:
        return self.data["plan"]

    @property
    def cap_usd(self) -> float:
        return float(self.plan.get("cap_usd") or 0.0)

    @property
    def plan_has_ai(self) -> bool:
        """Whether Console's own AI comes with this house's plan. A relay from before it said so is taken by the allowance."""
        says = self.plan.get("ai")
        return says if isinstance(says, bool) else self.cap_usd > 0

    def own_key(self) -> dict[str, Any] | None:
        """The house's own OpenRouter key, when that's what its agent runs on: only on a plan without AI (inference.py)."""
        vault = getattr(self, "vault", None)
        if self.plan_has_ai or vault is None or not (secret := vault.secret(self.data.get("own_key"))):
            return None
        return {"base_url": OPENROUTER_URL, "key": secret}

    @callback
    def set_own_key(self, entry_id: str | None) -> None:
        self.data["own_key"] = entry_id
        self.changed()

    @property
    def shown_usd(self) -> float:
        """What this month's AI cost on the key in use, for the screens: the house's own key has no part in an allowance."""
        return float(self.month().get("own_usd") or 0.0) if self.own_key() else self.spend_usd

    @property
    def spend_usd(self) -> float:
        """This month's cloud-agent spend: what this box counted from each model call, or what the
        relay read from OpenRouter, whichever is higher."""
        counted = float(self.month()["spend_usd"])
        relay = self.data.get("relay_spend") or {}
        if relay.get("period") == self.period:
            return max(counted, float(relay.get("usd") or 0.0))
        return counted

    @property
    def used(self) -> float:
        """The share of this month's allowance that's used, 0 to 1 and beyond (rounded, so that
        $0.04 of $0.05 is 80% and not a hair under). Nothing, on a plan that has no allowance."""
        if not self.plan_has_ai:
            return 0.0
        share = round(self.spend_usd / self.cap_usd, 6) if self.cap_usd else 0.0
        if self.data.get("limit_hit") == self.period:
            return max(1.0, share)
        return share

    def key(self) -> dict[str, Any] | None:
        """The inference key if there is one and it hasn't expired. Ask for it with inference.key before using it: Console's
        own is used only while its site can be reached."""
        if not self.plan_has_ai:
            return self.own_key()
        inference = self.data.get("inference")
        if not inference or not inference.get("key"):
            return None
        expires = inference.get("expires_at")
        if expires and datetime.fromisoformat(expires) <= self.now():
            return None
        return inference

    def chosen(self, key: str) -> bool:
        """What the household chose for one of its off switches, whatever the operator's says."""
        return bool((self.data.get("switches") or {}).get(key, True))

    def switch(self, key: str) -> bool:
        """Whether it's on: what they chose, unless Console's operator has this house turned off."""
        return self.chosen(key) and not (self.turned_off and key in OPERATORS)

    # --- the operator's switch (console-home protocol/operator-access.md) --------------------------

    @property
    def turned_off(self) -> bool:
        """Console's operator turned off the agent and cloud access for this house."""
        return self.data.get("operator_access") == "off"

    def theirs_to_change(self) -> None:
        """Raises for a change to the agent or cloud access while the operator has both turned off: it would do nothing
        now, and be a surprise once they're on again."""
        if self.turned_off:
            raise TurnedOff

    @callback
    def operator_says(self, on: bool) -> None:
        """The relay said how the operator's switch stands. Off: the key and every token are dropped and what an agent
        is doing here ends now. What the household chose, and everything it keeps, stays as it is."""
        if on != self.turned_off:
            return
        self.data["operator_access"] = "on" if on else "off"
        if not on:
            self.data |= dict.fromkeys(("inference", "agent", "browser", *HANDED))
            for stop in {*self.stops.values(), *(task.stop for task in self.tasks.running)}:
                stop.press()
        self.changed()
        self._close_what_is_off()

    @callback
    def hub_asked(self) -> None:
        """The hub asked whether to stay connected, in the way that tells it whose switch is off (relay_api.AccessView)."""
        knew, self._hub_asked = self.hub_knows(), time.monotonic()
        if self.turned_off and not knew:
            self._tell()

    def hub_knows(self) -> bool:
        """Whether the hub here tells the operator's switch from the household's. An older one hangs up on any `off` in
        switch.console_cloud_access, and then the operator couldn't turn it on again."""
        return self._hub_asked is not None and time.monotonic() - self._hub_asked < HUB_ASKS_S

    def handed(self, what: str) -> str | None:
        """One of the tokens the relay handed over (`HANDED`), while it's good and there's a site to use it at."""
        got = self.data.get(what)
        if not isinstance(got, dict) or not got.get("token") or not self.data.get("site"):
            return None
        try:
            return str(got["token"]) if datetime.fromisoformat(got["expires_at"]) > self.now() else None
        except (KeyError, TypeError, ValueError):
            return None

    @callback
    def set_switch(self, key: str, on: bool) -> None:
        if key in OPERATORS:
            self.theirs_to_change()
        self.data.setdefault("switches", {"cloud": True, "ai": True, "updates": True, "metrics": True})[key] = bool(on)
        self.changed()
        self._close_what_is_off()

    @callback
    def _close_what_is_off(self) -> None:
        for used in ("browsers", "phones"):
            if (open_now := getattr(self, used, None)) is not None:
                open_now.switched()

    def feature(self, key: str) -> bool:
        """Whether one of the AI features is on (features.py)."""
        from . import features  # noqa: PLC0415

        return features.is_on(self, key)

    def cloud_state(self) -> str:
        """operator_off (Console's operator turned it off), ai_off or cloud_off (a kill switch is off), ok,
        near_limit, over_limit, free_plan (a plan without AI, and no OpenRouter key of the house's own), or not_linked
        (no usable key: never linked, or the relay has been out of reach for longer than a key lasts)."""
        if self.turned_off:
            return "operator_off"
        if not self.switch("ai"):
            return "ai_off"
        if not self.switch("cloud"):
            return "cloud_off"
        if self.own_key():
            return "ok"
        if self.data.get("unlinked") or not self.data.get("linked_at"):
            return "not_linked"
        if not self.plan_has_ai:
            return "free_plan"
        if self.used >= STOP_AT:
            return "over_limit"
        if self.key() is None:
            return "not_linked"
        if self.used >= WARN_AT:
            return "near_limit"
        return "ok"

    @callback
    def add_spend(self, usd: float, path: str | None = None, model: str | None = None) -> None:
        counts = "own_usd" if self.own_key() else "spend_usd"  # the house's own key never counts toward an allowance
        self.month()[counts] = round(float(self.month().get(counts) or 0.0) + max(usd, 0.0), 6)
        if model:
            row = self.month().setdefault("by_model", {}).setdefault(model, {"calls": 0, "spend_usd": 0.0})
            row["calls"] += 1
            row["spend_usd"] = round(float(row["spend_usd"]) + max(usd, 0.0), 6)
        if path := path or PATH.get():
            row = self._path_row(path)
            row["spend_usd"] = round(float(row["spend_usd"]) + max(usd, 0.0), 6)
        self.changed()

    @callback
    def browser_spend(self, usd: float, turn: bool = False, what: str = "browser") -> None:
        """What using websites, or apps (`what` is "phone"), cost this month, for the AI features tab. It's part of what's
        counted above."""
        row = self.month().setdefault(what, {"turns": 0, "spend_usd": 0.0})
        row["turns"] += int(turn)
        row["spend_usd"] = round(float(row["spend_usd"]) + max(usd, 0.0), 6)

    def _path_row(self, path: str) -> dict[str, Any]:
        return self.month().setdefault("by_path", {}).setdefault(path, {"turns": 0, "spend_usd": 0.0})

    @callback
    def count_path(self, path: str) -> None:
        """One request on a path that isn't an agent turn (a tap on a suggested routine)."""
        self._path_row(path)["turns"] += 1
        self.changed()

    def paths(self, period: str | None = None) -> dict[str, dict[str, Any]]:
        """This month's turns and spend by where the requests came from."""
        month = self.data["months"].get(period or self.period) or {}
        return {k: dict(v) for k, v in (month.get("by_path") or {}).items()}

    @callback
    def limit_reached(self) -> None:
        if self.own_key():
            return  # OpenRouter's word about the house's own key: it may have credit again any minute
        self.data["limit_hit"] = self.period
        self.changed()

    @callback
    def count_turn(
        self, route: str, category: str, ok: bool, agent: str = "console", topic: str | None = None,
        path: str | None = None, asker: str | None = None,
    ) -> None:
        if agent == "console" and (clock := CLOCK.get()):
            clock.note(route=route, category=category, ok=ok)
        path = path or PATH.get()
        began = STARTED.get()
        ms = (time.monotonic() - began) * 1000 if began is not None else None
        metrics.turn(self, route, category, ok, path, ms, asker=asker or ASKER.get())
        if path:
            self._path_row(path)["turns"] += 1
        if topic:
            waiting = self._topics()["pending"].setdefault(self.period, {})
            waiting[topic] = waiting.get(topic, 0) + 1
        month = self.month()
        month["turns"] += 1
        month["ok" if ok else "failed"] += 1
        month["by_route"][route] = month["by_route"].get(route, 0) + 1
        month["by_category"][category] = month["by_category"].get(category, 0) + 1
        month["by_agent"][agent] = month["by_agent"].get(agent, 0) + 1
        self.changed()

    def summary(self, period: str | None = None) -> dict[str, Any]:
        """The monthly usage summary: exactly what is sent to the relay, and what the household sees."""
        period = period or self.period
        month = self.data["months"].get(period) or _empty_month()
        spend = self.spend_usd if period == self.period else float(month["spend_usd"])
        return {
            "period": period,
            "spend_usd": round(spend, 4),
            "turns": month["turns"],
            "ok": month["ok"],
            "failed": month["failed"],
            "by_route": dict(month["by_route"]),
            "by_category": dict(month["by_category"]),
            "by_agent": dict(month["by_agent"]),
        }

    # --- topics: what kind of thing each request was ------------------------------------------------

    def _topics(self) -> dict[str, Any]:
        kept = self.data.get("topics")
        if not isinstance(kept, dict) or "pending" not in kept:
            kept = self.data["topics"] = {"pending": {}, "sending": None}
        return kept

    @callback
    def topics_batch(self) -> dict[str, Any] | None:
        """The batch of topic counts to send to the relay, or None. A batch is frozen the first time it
        is asked for: it goes out unchanged until the relay says it was counted (topics_counted), so
        nothing is counted twice or lost. Requests made meanwhile wait for the next batch."""
        kept = self._topics()
        if kept.get("sending") is None and any(kept["pending"].values()):
            kept["sending"] = {"batch": uuid.uuid4().hex, "counts": kept["pending"]}
            kept["pending"] = {}
            self.changed()
        return kept.get("sending")

    @callback
    def topics_counted(self, batch: str) -> None:
        kept = self._topics()
        if kept.get("sending") and kept["sending"].get("batch") == batch:
            kept["sending"] = None
            self.changed()

    def topics_waiting(self) -> dict[str, dict[str, int]]:
        """Every topic count on this box that the relay hasn't confirmed, by month: what the household
        is shown on the Console page."""
        kept = self._topics()
        out: dict[str, dict[str, int]] = {}
        for counts in (kept["pending"], (kept.get("sending") or {}).get("counts") or {}):
            for period, topics in counts.items():
                month = out.setdefault(period, {})
                for topic, n in topics.items():
                    month[topic] = month.get(topic, 0) + n
        return out

    # --- what the relay hands over ----------------------------------------------------------------

    @callback
    def apply_relay_config(self, config: dict[str, Any]) -> None:
        if "inference" in config:
            self.data["inference"] = config["inference"]
        self.data["browser"] = config.get("browser") if isinstance(config.get("browser"), dict) else None
        for handed in HANDED:  # kept the way the browser's is: what the relay didn't send this time is gone
            self.data[handed] = config.get(handed) if isinstance(config.get(handed), dict) else None
        if (adapters := getattr(self, "adapters", None)) is not None:  # adapters.py: a good moment to look for one that's missing
            adapters.handed_over()
        if config.get("plan"):
            self.data["plan"] = DEFAULT_PLAN | config["plan"]
            if not self.plan_has_ai:
                self.data["inference"] = None  # Console's key goes with the plan
        if config.get("spend"):
            self.data["relay_spend"] = config["spend"]
        if isinstance(config.get("site"), str) and config["site"].startswith("https://"):
            self.data["site"] = config["site"].rstrip("/")
        # Where the agent's loop runs (harness.py). Whatever isn't plainly "cloud" is the box, and so is a handover without it.
        self.data["harness"] = "cloud" if config.get("harness") == "cloud" else "box"
        self.data["agent"] = config.get("agent") if isinstance(config.get("agent"), dict) else None
        if isinstance(config.get("topics_applied"), str):
            self.topics_counted(config["topics_applied"])
        # The relay knows what OpenRouter has counted: it says whether the month's allowance is spent.
        self.data["limit_hit"] = self.period if config.get("over") and self.plan_has_ai else None
        self.data["linked_at"] = self.now().isoformat()
        self.changed()
