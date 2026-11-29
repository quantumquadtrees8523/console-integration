"""Reports to Console's maker: a complaint about one of the agent's replies, a feature request, or a bug
(console-relay protocol/reports.md). The one thing a household's words can leave the box in, and only
when a person taps Send on exactly what goes.

The agent can write a draft (conversation.py, `console_report`) and nothing more: a draft is kept with its
reply in that person's chat thread (history.py) and drawn under it as the exact title and text, with Send
and Don't send. Only `console/report/send`, which a person's tap in Home Assistant calls, sends one. What is
sent is `body()`: the same title and text, to the byte, which the relay files in Linear unchanged.

Nothing here is logged or put in Console's store. The token the relay hands over for sending reports is
in the store, like the inference key.
"""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime
import json
import logging
import re
import secrets
import time
from typing import Any

from aiohttp import ClientError, ClientTimeout

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import metrics, wording
from .const import VERSION

_LOGGER = logging.getLogger(__name__)
V = 1
KINDS = ("complaint", "feature", "bug")
MAX_BYTES = 64 * 1024  # the relay's cap (reports.md)
TITLE_MAX = 120
TEXT_MAX = 60_000
NOTE_MAX = 2000
ENTITIES_KEPT = 20  # in one snapshot
ATTR_MAX = 80  # characters of one attribute's value in a snapshot
TIMEOUT_S = 20
_ENTITY = re.compile(r"\b([a-z_]+\.[a-z0-9_]+)\b")
ERRORS_KEPT = 20  # Console's own recent warnings and errors, in memory, for a bug report
BUG_DRAFT_S = 30 * 60  # how long a bug report's preview can still be sent
_SKIP_ATTRS = {"friendly_name", "icon", "entity_picture", "supported_features", "supported_color_modes", "attribution"}


# --- what is sent: one body, the same bytes the person was shown --------------------------------------


def body(kind: str, title: str, text: str) -> bytes:
    """The report exactly as it goes to the relay. The title and text inside it are, to the byte, what the
    person was shown."""
    return json.dumps({"v": V, "kind": kind, "title": title, "text": text}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def fits(kind: str, title: str, text: str) -> tuple[str, str]:
    """A title on one line and short enough, and a text that keeps the whole body under the relay's cap."""
    title = " ".join(str(title or "").split())
    if len(title) > TITLE_MAX:
        title = title[: TITLE_MAX - 1].rstrip() + "…"
    text = str(text or "")[:TEXT_MAX]
    while len(body(kind, title, text)) > MAX_BYTES:
        text = text[: int(len(text) * 0.9)].rstrip() + "\n…"
    return title, text


# --- the house at the time of a reply -------------------------------------------------------------------


def entities_in(hass: HomeAssistant, *texts: Any) -> list[str]:
    """The house's entity ids that appear in these (a turn's tool calls and what came back), in order."""
    found: list[str] = []
    for text in texts:
        flat = text if isinstance(text, str) else json.dumps(text, default=str, ensure_ascii=False)
        for entity_id in _ENTITY.findall(flat or ""):
            if entity_id not in found and hass.states.get(entity_id) is not None:
                found.append(entity_id)
    return found


def _value(value: Any) -> str:
    shown = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return shown if len(shown) <= ATTR_MAX else shown[: ATTR_MAX - 1] + "…"


def house_at(hass: HomeAssistant, entity_ids: list[str]) -> list[dict[str, Any]]:
    """What the things a turn touched or read showed when its reply was given. Kept with the reply in the
    person's thread on the box, and sent only inside a complaint they chose to send."""
    out = []
    for entity_id in list(dict.fromkeys(entity_ids or []))[:ENTITIES_KEPT]:
        state = hass.states.get(entity_id)
        if state is None:
            continue
        attrs = {k: _value(v) for k, v in state.attributes.items() if k not in _SKIP_ATTRS}
        out.append({"id": entity_id, "name": state.name, "state": state.state, "changed": state.last_changed.isoformat(), "attributes": attrs})
    return out


def versions(hass: HomeAssistant) -> dict[str, str | None]:
    sunrise = hass.data.get("integrations", {}).get("sunrise")
    return {"console": VERSION, "sunrise": str(sunrise.version) if sunrise and sunrise.version else None, "home_assistant": HA_VERSION}


# --- the drafts -------------------------------------------------------------------------------------------


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line.strip() else ">" for line in str(text or "").strip().splitlines()) or "> (nothing)"


def _steps(steps: list[dict[str, Any]]) -> str:
    rows = []
    for n, step in enumerate(steps or [], 1):
        line = f"{n}. {step.get('title') or 'Step'}{' (failed)' if step.get('failed') else ''}"
        detail = " ".join(str(step.get("detail") or "").split())
        if detail:
            line += f": {detail}"
        if step.get("result"):
            line += f" → {' '.join(str(step['result']).split())}"
        rows.append(line)
    return "\n".join(rows) or wording.REPORT["no_steps"]


def _house(house: list[dict[str, Any]]) -> str:
    rows = []
    for thing in house or []:
        attrs = ", ".join(f"{k}: {v}" for k, v in (thing.get("attributes") or {}).items())
        rows.append(f"- `{thing['id']}` ({thing.get('name')}): {thing.get('state')}, changed {thing.get('changed')}{f'; {attrs}' if attrs else ''}")
    return "\n".join(rows) or wording.REPORT["no_house"]


def _about(hass: HomeAssistant, route: str | None = None, ms: Any = None) -> str:
    v = versions(hass)
    line = f"Console {v['console']} · Sunrise {v['sunrise'] or wording.REPORT['none']} · Home Assistant {v['home_assistant']}"
    if route:
        line += f"\n{wording.REPORT['route']}: {route}" + (f", {round(int(ms) / 1000, 1)} s" if isinstance(ms, int | float) else "")
    return line


def subject(messages: list[dict[str, Any]], about: Any = None) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
    """The reply a complaint is about, and the request it answered. `about` counts back through Console's
    replies (1 is the newest). With none named: the newest reply rated down that hasn't been reported, or
    else the newest reply. Console's own question about a complaint is never the subject."""
    replies = [i for i, m in enumerate(messages) if m.get("who") == "console" and not m.get("asks")]
    if not replies:
        return None
    try:
        back = int(about) if about is not None else 0
    except (TypeError, ValueError):
        back = 0
    if 1 <= back <= len(replies):
        index = replies[-back]
    else:
        rated = [i for i in replies if messages[i].get("rating") == "down" and (messages[i].get("report") or {}).get("state") != "sent"]
        index = rated[-1] if rated else replies[-1]
    asked = next((messages[i] for i in range(index - 1, -1, -1) if messages[i].get("who") == "you"), None)
    return messages[index], asked


def complaint(hass: HomeAssistant, note: str, reply: dict[str, Any], asked: dict[str, Any] | None) -> tuple[str, str]:
    """A complaint's title and text: what went wrong in the person's words, the request, the reply, the
    agent's steps, and the house when the reply was given."""
    words = wording.REPORT
    note = str(note or "").strip()[:NOTE_MAX]
    meta = reply.get("meta") or {}
    text = "\n\n".join([
        f"**{words['what_went_wrong']}**\n\n{_quote(note)}",
        f"**{words['asked']}**\n\n{_quote((asked or {}).get('text') or '')}",
        f"**{words['reply']}**\n\n{_quote(reply.get('text') or '')}",
        f"**{words['steps']}**\n\n{_steps(reply.get('steps') or [])}",
        f"**{words['house']}** ({reply.get('at')})\n\n{_about(hass, meta.get('route'), meta.get('ms'))}\n\n{_house(reply.get('house') or [])}",
    ])  # fmt: skip
    return fits("complaint", f"{words['complaint_title']}: {note or (asked or {}).get('text') or reply.get('text') or ''}", text)


def feature(hass: HomeAssistant, note: str, house: list[dict[str, Any]] | None) -> tuple[str, str]:
    """A feature request's title and text: the request in the person's words, and the house only if they
    chose to add it (`house` is None otherwise)."""
    words = wording.REPORT
    note = str(note or "").strip()[:NOTE_MAX]
    parts = [f"**{words['request']}**\n\n{_quote(note)}"]
    if house is not None:
        parts.append(f"**{words['house_now']}**\n\n{_about(hass)}\n\n{_house(house)}")
    return fits("feature", f"{words['feature_title']}: {note}", "\n\n".join(parts))


def draft_in_chat(
    hass: HomeAssistant, data, user_id: str | None, thread_id: str | None, args: dict[str, Any], seen: list[str] | None = None
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The agent asked for a draft. Returns what the model is told, and the draft to show the person (None
    when there is nothing to draft). Sends nothing: there is no way to send from here."""
    kind = str(args.get("kind") or "")
    if not user_id or not thread_id:
        return {"error": "Reports can only be drafted in a signed-in person's chat."}, None
    if kind == "feature":
        if not str(args.get("note") or "").strip():
            return {"error": "A feature request needs the request itself in note."}, None
        house = None
        if args.get("add_house") is True:  # only when the person asked for it
            replies = [m for m in data.history.context(user_id, thread_id, 10_000) if m.get("who") == "console"]
            house = house_at(hass, [*(seen or []), *[t["id"] for t in (replies[-1].get("house") or [])]] if replies else list(seen or []))
        title, text = feature(hass, str(args.get("note")), house)
        return _shown(), {"kind": kind, "title": title, "text": text, "state": "draft"}
    if kind != "complaint":
        return {"error": "kind must be complaint or feature."}, None
    messages = data.history.context(user_id, thread_id, 10_000)
    found = subject(messages[:-1] if messages and messages[-1].get("who") == "you" else messages, args.get("about"))
    if found is None:
        return {"error": "There is no reply of yours in this chat for a complaint to be about."}, None
    reply, asked = found
    title, text = complaint(hass, str(args.get("note") or ""), reply, asked)
    return _shown() | {"about": (reply.get("text") or "")[:200]}, {"kind": kind, "title": title, "text": text, "state": "draft"}


def _shown() -> dict[str, Any]:
    """What the model is told once a draft is on the person's screen."""
    return {
        "shown": True,
        "sent": False,
        "next": "The person now sees exactly this report under your reply, with Send and Don't send. Nothing is sent "
        "unless they tap Send. In one short sentence ask them to check it and tap Send if it's right. Never say it was sent.",
    }


# --- bugs, from the button on each of Console's pages ------------------------------------------------------


class RecentErrors(logging.Handler):
    """Console's own recent warnings and errors, held in memory for a bug report: when, how bad, which part
    of Console, the line of code's own words with nothing filled in, and the kind of error. Never what was
    filled in (which could be something a person said), and never written anywhere."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.kept: deque[dict[str, str]] = deque(maxlen=ERRORS_KEPT)

    def emit(self, record: logging.LogRecord) -> None:
        what = record.msg if isinstance(record.msg, str) else type(record.msg).__name__
        error = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else ""
        self.kept.append({
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="seconds"),
            "level": record.levelname.lower(),
            "where": record.name.removeprefix("custom_components."),
            "what": what[:200],
            "error": error,
        })  # fmt: skip


def _error_line(error: dict[str, str]) -> str:
    kind = f" ({error['error']})" if error.get("error") else ""
    return f"- {error['at']} {error['level']} `{error['where']}`: {error['what']}{kind}"


def bug(hass: HomeAssistant, data, page: str, note: str) -> tuple[str, str]:
    """A bug report's title and text: what went wrong (optional, in the person's words), which page, the
    versions, and Console's own recent errors without message text."""
    words = wording.REPORT
    note = str(note or "").strip()[:NOTE_MAX]
    errors = list(data.errors.kept) if getattr(data, "errors", None) else []
    rows = "\n".join(_error_line(e) for e in errors)
    text = "\n\n".join([
        f"**{words['what_went_wrong']}**\n\n{_quote(note) if note else words['no_note']}",
        f"**{words['page']}**\n\n{wording.METRIC_NAMES['screens'].get(page, page)} (`{page}`)",
        f"**{words['versions']}**\n\n{_about(hass)}",
        f"**{words['errors']}**\n\n{rows or words['no_errors']}",
    ])  # fmt: skip
    return fits("bug", f"{words['bug_title']}: {note or wording.METRIC_NAMES['screens'].get(page, page)}", text)


def bug_draft(hass: HomeAssistant, data, user_id: str, page: str, note: str) -> dict[str, str]:
    """A bug report to show the person, held in memory until they send it or it runs out."""
    return _held(data, user_id, "bug", *bug(hass, data, page, note))


def plan(data, note: str) -> tuple[str, str]:
    """A request for more credits (CON-57), as a feature request: what they'd like (their words if they added
    any, else the pre-written ask) and the plan. Nothing about the house or its people."""
    from .credits import credits  # noqa: PLC0415
    from .state import next_reset  # noqa: PLC0415

    words = wording.REPORT
    note = str(note or "").strip()[:NOTE_MAX]
    asked = note or words["plan_default"]
    now = wording.plan_now(data.plan, credits(data.spend_usd), credits(data.cap_usd), min(999, int(data.used * 100)), next_reset(data.now()))
    text = f"**{words['plan_asked']}**\n\n{_quote(asked)}\n\n**{words['plan_now']}**\n\n{now}"
    return fits("feature", f"{words['plan_title']}: {asked}", text)


def plan_draft(data, user_id: str, note: str) -> dict[str, str]:
    """A request for more credits to show the person, held like a bug report until they send it or it runs out."""
    return _held(data, user_id, "feature", *plan(data, note))


def _held(data, user_id: str, kind: str, title: str, text: str) -> dict[str, str]:
    drafts = data.bug_drafts
    for old in [k for k, d in drafts.items() if time.monotonic() - d["made"] > BUG_DRAFT_S]:
        del drafts[old]
    draft_id = secrets.token_hex(8)
    drafts[draft_id] = {"user_id": user_id, "kind": kind, "title": title, "text": text, "made": time.monotonic()}
    return {"id": draft_id, "title": title, "text": text}


# --- sending: only from a person's tap ---------------------------------------------------------------------


def _token(data) -> str | None:
    held = data.data.get("reports") or {}
    token, expires = held.get("token"), held.get("expires_at")
    if not token:
        return None
    try:
        if expires and datetime.fromisoformat(expires) <= data.now():
            return None
    except ValueError:
        return None
    return token


async def send(hass: HomeAssistant, data, kind: str, title: str, text: str) -> dict[str, Any]:
    """Send one report the person tapped Send on, exactly as they saw it. Returns {ok, ref} or {ok: False,
    reason}, and the sentence to show them. Never logs the report."""
    reason, ref = None, None
    site, token = data.data.get("site"), _token(data)
    if kind not in KINDS or (title, text) != fits(kind, title, text):
        reason = "schema"
    elif not data.switch("cloud"):
        reason = "cloud_off"
    elif data.data.get("unlinked"):
        reason = "unlinked"
    elif not (isinstance(site, str) and site.startswith("https://")) or token is None:
        reason = "not_offered"
    else:
        try:
            async with async_get_clientsession(hass).post(
                f"{site}/_console/reports",
                data=body(kind, title, text),
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                timeout=ClientTimeout(total=TIMEOUT_S),
            ) as answer:
                got = await answer.json(content_type=None)
            if isinstance(got, dict) and got.get("ok") is True and isinstance(got.get("ref"), str):
                ref = got["ref"][:40]
            else:
                found = got.get("reason") if isinstance(got, dict) else None
                reason = found if found in wording.REPORT_NOT_SENT else "relay"
        except (ClientError, TimeoutError, ValueError):
            reason = "unreachable"
    metrics.reported(data, kind, reason is None)
    data.changed()
    if reason:
        _LOGGER.info("Console: a report wasn't sent (%s)", reason)
        return {"ok": False, "reason": reason, "said": wording.REPORT_NOT_SENT.get(reason, wording.REPORT_NOT_SENT["relay"])}
    return {"ok": True, "ref": ref, "said": wording.report_sent(ref)}
