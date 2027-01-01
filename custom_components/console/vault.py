"""The vault: the house's keys, passwords and notes, for the people here and for Console (console-home protocol/vault.md).

Who sees what (owner, 2026-12-30):

- **A model never sees a secret.** It sees `rows()`: an id, a label, the kind, the website and the username. Where a value
  goes it writes `vault:<id>`, and this box puts the value in: a setup's field (installer.py), a website's password field
  (browse.py), a reauthentication. Values come from a person typing in Console settings, from this box making one up, or
  from a web page's own text, taken straight from the browser (`keep`).
- **It's sealed on the box.** Everything is one AES-256-GCM blob in `.storage/console_vault`. The key that opens it is
  not in `.storage`: it's `KEY_FILE`, a file of its own in Home Assistant's folder that only Home Assistant's user can
  read. So a copy of `.storage` alone opens nothing. A whole Home Assistant backup holds both, and Console has those
  encrypted (backups.py).
- **Console's site holds a sealed copy it can't open**, sent with the handover's `vault` token whenever it changed. A
  recovery phrase, shown once in Console settings and kept nowhere, wraps the key (scrypt) and goes along, so a box that
  replaces this one can open the copy with the phrase.
- **The box is small.** At most `MOST` entries, each part with a size of its own, and the sealed blob never more than
  the site takes (`SEALED_MAX`). It's written when something changed and never otherwise.
- **A person can see their own.** Administrators, in Console settings, after a tap; each showing is counted.

Rolling: when an entry's secret changes, what uses it (`used_by`: which setup, which field) gets the new one through
Home Assistant's own reauthentication or reconfiguration, and what couldn't be updated is said plainly.
"""

from __future__ import annotations

import base64
import contextlib
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import secrets
import string
import time
from typing import TYPE_CHECKING, Any
import uuid

import aiohttp
from aiohttp import web
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, ConfigEntry
from homeassistant.core import HassJob, HomeAssistant, callback
from homeassistant.data_entry_flow import FlowError, FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import llm
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store

from . import extras, wording
from .const import DOMAIN, PATH_CHAT
from .state import PATH

if TYPE_CHECKING:
    from .state import ConsoleData

_LOGGER = logging.getLogger(__name__)

STORAGE_KEY = "console_vault"
KEY_FILE = ".console/vault.key"  # in Home Assistant's folder, outside .storage
MOST = 200  # entries
SECRET_MAX, NOTE_MAX = 4096, 2048  # bytes
LABEL_MAX, SITE_MAX, USERNAME_MAX = 80, 120, 120  # characters
USES_MAX = 16  # setups one entry can be used by
SEALED_MAX = 256 * 1024  # bytes of the sealed blob, before it's written as base64: what Console's site takes
WRAPPED_MAX = 4096  # and of the wrapped key (it is 76)
KINDS = ("login", "key", "note")
PERSON, AGENT = "person", "agent"
REF = re.compile(r"vault:([0-9a-f]{12})")
SEND_S = 5  # how long after a change the sealed copy goes to the site, so several changes go as one
ASKED_S = 10 * 60  # how long a "shall I forget it?" stands
PAGES = 4  # of a reauthentication, before Console gives up on it
_AAD = b"console-vault-1"
_SCRYPT = {"length": 32, "n": 2**15, "r": 8, "p": 1}  # about 32 MB for a moment, once, when a phrase is made or used
PHRASE_WORDS = 12  # of 256: 96 bits, behind scrypt
# Short everyday words, none that sounds or looks like another: it gets read from paper, or to someone over the phone.
WORDS = (
    "acorn amber anchor apple april arrow aspen attic autumn badge baker bamboo banjo barley basil beach bison blanket bloom "
    "bonnet bottle branch bread breeze bridge bronze brook bubble bucket butter button cabin cactus camel candle canyon carpet "
    "castle cedar cello cherry chimney cider cinder circle clover cobalt cocoa comet copper coral cotton cradle cricket crystal "
    "cushion daisy dapple denim desert diamond dolphin donkey dragon drizzle eagle ember engine falcon fennel ferry fiddle "
    "finch flannel flour forest fossil fountain frost galaxy garden garlic ginger glacier goblet gravel guitar hammer harbor "
    "harvest hazel hedge heron honey horizon island ivory jacket jasmine jigsaw juniper kettle kitten ladder lagoon lantern "
    "laurel lemon lentil lilac linen lizard lobster locket lotus lumber magnet mango maple marble meadow melon mitten monsoon "
    "mosaic muffin mustard napkin nectar nutmeg oasis ocean olive onion orange orchid otter oyster paddle panda pantry "
    "paprika parcel pebble pelican pencil pepper piano pickle pigeon pillow pirate planet plaster plum pocket pollen pony "
    "poppy potato prairie pretzel pumpkin puppet quartz quill rabbit radish raft rainbow raven ribbon river robin rocket "
    "saddle saffron salmon sandal sapphire satin saucer scarf shadow shelter silver sketch slipper smoke sparrow spindle "
    "spruce squirrel stable starling stream sugar summit sunset tablet tangle teapot thimble thistle thunder ticket timber "
    "toffee tomato trellis trumpet tulip tunnel turnip turtle umbrella valley velvet vessel violet walnut walrus wander "
    "whisker willow window winter wisdom yarrow zephyr zipper almond barrel beacon canoe dahlia feather gazelle "
    "hickory iguana jungle kernel lichen mirror nickel ostrich parsley quiver reindeer sorrel tundra urchin vanilla wagon "
    "yogurt zinnia"
).split()
assert len(WORDS) == len(set(WORDS)) == 256
_MAKES = string.ascii_letters + string.digits  # what a made-up password is made of: every website takes these
MADE_LENGTH = 24
HIDES_FROM = 6  # characters: a secret at least this long is taken out of what a model reads of a page (Vault.redact)
# A setup's field that a username goes in, and the one a secret goes in (installer.py asks the same of its pages).
ACCOUNT = re.compile(r"user(name)?$|e-?mail|login|account", re.IGNORECASE)
# A field that isn't typed as dots takes a secret only when a whole part of its name says it is one (`api_key`,
# `access_token`, `pin`), and never when any of it says its value ends up where people read it (`key_id`, `public_key`,
# `zip_code`, `token_url`): a setup makes its own name out of such a field, and names are shown and told to models.
# When unsure it is no, and the person is asked.
SECRET_NAME = re.compile(r"(?:^|[_.\s-])(?:password|passwd|passcode|passphrase|token|secret|api_?key|key|psk|pin|otp)(?:$|[_.\s-])", re.IGNORECASE)
SHOWN = re.compile(
    r"user|e-?mail|login|account|phone|name|title|label|host|address|url|uri|(?:^|[_.\s-])ip(?:$|[_.\s-])|port|path|file|region|country|language"
    r"|(?<!pass)code|zip|post|station|place|city|town|street|location|area|zone|site|domain|server|broker|topic|description|prefix|suffix"
    r"|(?:^|[_.\s-])id(?:$|[_.\s-])|ident|uuid|serial|model|device|entity|public|pub(?:$|[_.\s-])|type|hint|number|version|expir|length",
    re.IGNORECASE,
)
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")  # apiKey is api_key


class Refused(ValueError):
    """It can't be kept, changed or opened. The words are for the person, and safe for a model."""


@dataclass(frozen=True)
class Pushed:
    """What became of a changed secret in the things that use it, by the names their setups go by."""

    updated: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()

    def view(self) -> dict[str, Any]:
        return {"updated": list(self.updated), "not_updated": list(self.failed), "says": wording.vault_pushed(self.updated, self.failed)}


def ref(value: Any) -> str | None:
    """The entry a `vault:<id>` names, when that's all the value is."""
    found = REF.fullmatch(value.strip()) if isinstance(value, str) else None
    return found[1] if found else None


def host_of(site: str) -> str:
    """A website as its name alone: no https, no www, no page, and a name in another alphabet in its xn-- form."""
    name = re.sub(r"^[a-z]+://", "", site.strip().lower()).split("/")[0].split("@")[-1].split(":")[0].removeprefix("www.")
    if not name.isascii():
        with contextlib.suppress(UnicodeError):
            name = name.encode("idna").decode("ascii")
    return name


# Names that many unrelated websites sit under: co.uk, github.io, duckdns.org, s3.amazonaws.com. What is kept for one
# of these is for that very name and nothing under it, and what is kept for a website never reaches across one. The
# list is publicsuffix.org's, both sections, as a file beside this one (about 10,000 rules, 145 KB; a megabyte or so in
# memory), with a few names it leaves out. It is read once, off the event loop, when the vault loads. Until then, and
# for any name whose ending it doesn't know (.lan, .local, a typing mistake), a name is taken for a shared one: a login
# is then used on the exact website it was kept for and nowhere else.
SHARED_FILE = Path(__file__).parent / "shared_sites.txt"
ALSO_SHARED = frozenset({
    "wordpress.com", "tumblr.com", "glitch.me", "substack.com", "medium.com", "weebly.com", "wixsite.com", "squarespace.com",
    "square.site", "livejournal.com", "typepad.com", "neocities.org", "itch.io", "bandcamp.com", "atlassian.net", "zendesk.com",
    "freshdesk.com", "sharepoint.com", "slack.com", "my.salesforce.com", "force.com", "notion.site", "gitbook.io", "ghost.io",
    "canva.site", "framer.website", "framer.app", "carrd.co", "home.blog", "godaddysites.com", "jimdosite.com", "mystrikingly.com",
    "webnode.page", "bubbleapps.io", "replit.app", "repl.co", "githubusercontent.com", "googleusercontent.com", "amazonaws.com",
    "cloudfront.net", "azurewebsites.net", "windows.net", "nabu.casa", "tplinkdns.com", "asuscomm.com", "myqnapcloud.com",
    "quickconnect.to", "remotewd.com", "myfritz.net", "ddns.net", "hopto.org", "zapto.org", "sytes.net", "no-ip.org", "no-ip.biz",
})  # fmt: skip
_shared: frozenset[str] | None = None


def read_shared() -> frozenset[str]:
    """The list, read from its file the first time. It reads a file, so not on the event loop."""
    global _shared  # noqa: PLW0603 (read once for the whole of Home Assistant; nothing of a house is in it)
    if _shared is None:
        lines = SHARED_FILE.read_text(encoding="ascii").splitlines()
        _shared = frozenset(line for line in lines if line and not line.startswith("//")) | ALSO_SHARED
    return _shared


def shared(name: str) -> bool:
    """Whether many unrelated websites sit under this name, or it isn't known whether they do."""
    labels = name.split(".")
    if _shared is None or len(labels) < 2 or not (labels[-1] in _shared or f"*.{labels[-1]}" in _shared):
        return True
    return name in _shared or (f"*.{'.'.join(labels[1:])}" in _shared and f"!{name}" not in _shared)


def part_of(host: str, kept: str, exact: bool = False) -> bool:
    """Whether a page at `host` is the website `kept`, or, unless `exact`, a part of it (`app.example.com` of
    `example.com`). A part only when every name from the page's own up to the kept one belongs to one owner: none of
    them is a name unrelated websites share. So what is kept for `duckdns.org` isn't for the strangers under it, and
    what is kept for `nabu.casa` isn't for a house under `ui.nabu.casa`."""
    if not host or not kept:
        return False
    if host == kept:
        return True
    if exact or not host.endswith(f".{kept}"):
        return False
    names = host.split(".")
    return not any(shared(".".join(names[at:])) for at in range(len(names) - kept.count(".")))


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _size(text: str) -> int:
    """How many bytes this base64 stands for: what the site's caps count. -1 when it isn't base64."""
    try:
        return len(base64.b64decode(text, validate=True))
    except ValueError:
        return -1


def _number(given: Any) -> int:
    return given if isinstance(given, int) and not isinstance(given, bool) and given >= 0 else 0


def _seal(key: bytes, entries: list[dict[str, Any]]) -> str:
    nonce = secrets.token_bytes(12)
    plain = json.dumps({"entries": entries}, ensure_ascii=False, separators=(",", ":")).encode()
    return _b64(nonce + AESGCM(key).encrypt(nonce, plain, _AAD))


def _open(key: bytes, sealed: str) -> list[dict[str, Any]] | None:
    """What's inside, or None when this key doesn't open it."""
    try:
        raw = base64.b64decode(sealed, validate=True)
        got = json.loads(AESGCM(key).decrypt(raw[:12], raw[12:], _AAD))
        return [row for row in got["entries"] if isinstance(row, dict) and row.get("id")]
    except (InvalidTag, ValueError, KeyError, TypeError):
        return None


def _stretch(phrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, **_SCRYPT).derive(phrase.encode())


def said_phrase(text: str) -> str:
    """A recovery phrase as it was made, however it was typed back: any spacing, any capitals, any punctuation."""
    return " ".join(re.findall(r"[a-z]+", text.lower()))


def _wrap(key: bytes, phrase: str) -> str:
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return _b64(salt + nonce + AESGCM(_stretch(phrase, salt)).encrypt(nonce, key, _AAD))


def _unwrap(wrapped: str, phrase: str) -> bytes | None:
    try:
        raw = base64.b64decode(wrapped, validate=True)
        return AESGCM(_stretch(phrase, raw[:16])).decrypt(raw[16:28], raw[28:], _AAD)
    except (InvalidTag, ValueError, TypeError):
        return None


def _read_key(path: Path) -> bytes | None:
    try:
        key = base64.b64decode(path.read_text(encoding="ascii").strip(), validate=True)
    except (OSError, ValueError):
        return None
    return key if len(key) == 32 else None


def _write_key(path: Path, key: bytes) -> None:
    """Whole or not at all, and never readable by anyone but Home Assistant's own user, even for a moment."""
    path.parent.mkdir(mode=0o700, exist_ok=True)
    os.chmod(path.parent, 0o700)
    new = path.with_suffix(".new")
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="ascii") as out:
        out.write(_b64(key))
        out.flush()
        os.fsync(out.fileno())
    os.chmod(new, 0o600)
    os.replace(new, path)


def _remove_key(path: Path) -> None:
    for old in (path, path.with_suffix(".new")):
        with contextlib.suppress(FileNotFoundError):
            old.unlink()
    with contextlib.suppress(OSError):
        path.parent.rmdir()


class Vault:
    """The entries, open in memory while Home Assistant runs, sealed everywhere else."""

    def __init__(self, hass: HomeAssistant, data: ConsoleData) -> None:
        self.hass, self.data = hass, data
        self._store: Store[dict[str, Any]] = Store(hass, 1, STORAGE_KEY, private=True)
        self._path = Path(hass.config.path(KEY_FILE))
        self._key: bytes | None = None
        self._entries: dict[str, dict[str, Any]] = {}
        # Beside the sealed blob: its number, which number the site has, when a phrase was made, how often a secret was shown.
        self._kept: dict[str, Any] = self._blank()
        self._found: dict[str, Any] | None = None  # a sealed copy the site has and this box can't open yet: memory only
        self._looked = False  # whether the site was asked for one
        self._send: Any = None
        # user id -> what they were asked a yes for: the entry to forget, or the entry to replace and the one that holds
        # the new secret, and when. One at a time for each person, in memory only.
        self._offers: dict[str, tuple[str, str | None, float]] = {}

    @staticmethod
    def _blank() -> dict[str, Any]:
        # `owed`: the site may still hold a copy this box let go of, which has to go before a new one is sent.
        return {"rev": 0, "sent": 0, "sealed": None, "wrapped": None, "phrase_at": None, "shown": 0, "shown_at": None, "owed": False}

    async def async_load(self) -> None:
        await self.hass.async_add_executor_job(read_shared)
        self._kept = self._blank() | (await self._store.async_load() or {})
        self._key = await self.hass.async_add_executor_job(_read_key, self._path)
        if self._key and self._kept["sealed"] and (entries := _open(self._key, self._kept["sealed"])) is not None:
            self._entries = {row["id"]: row for row in entries[:MOST]}

    # --- what it is now ----------------------------------------------------------------------------------

    @property
    def locked(self) -> bool:
        """There are keys, here or at Console's site, and this box can't open them: it needs the recovery phrase."""
        sealed = self._kept["sealed"] or (self._found or {}).get("sealed")
        return bool(sealed) and not self._entries and (self._key is None or _open(self._key, sealed) is None)

    def _must_be_open(self) -> None:
        if self.locked:
            raise Refused(wording.VAULT_LOCKED)

    @staticmethod
    def _row(entry: dict[str, Any]) -> dict[str, Any]:
        """One entry as a model may see it. `empty` says the person hasn't typed its secret yet."""
        row = {key: entry.get(key) or "" for key in ("id", "label", "kind", "site", "username")}
        if entry.get("app"):
            row["app"] = entry["app"]
        return row | ({"empty": True} if entry["kind"] != "note" and not entry.get("secret") else {})

    @callback
    def rows(self) -> list[dict[str, Any]]:
        """Everything kept, with nothing secret in it: for a model, a log or a screen before anyone taps."""
        return [self._row(entry) for entry in self._entries.values()]

    @callback
    def row(self, entry_id: str | None) -> dict[str, Any] | None:
        entry = self._entries.get(entry_id or "")
        return self._row(entry) if entry else None

    @callback
    def listing(self) -> dict[str, Any]:
        """The Keys tab: every entry without its secret, what uses it, and how the vault itself is."""
        rows = []
        for entry in self._entries.values():
            rows.append(self._row(entry) | {"made_by": entry.get("made_by"), "updated_at": entry.get("updated_at"), "used_by": self.uses(entry["id"]),
                                            "has_note": bool(entry.get("note"))})
        rows.sort(key=lambda row: (not row.get("empty"), row["label"].lower()))  # what waits for the person comes first
        return {"entries": rows, "locked": self.locked, "most": MOST, "kinds": wording.VAULT_KINDS, "words": wording.VAULT_WORDS,
                "phrase_at": self._kept["phrase_at"], "at_site": bool(self._kept["sent"]) and self._kept["sent"] >= self._kept["rev"],
                "shown": {"times": self._kept["shown"], "last": self._kept["shown_at"]},
                "limits": {"label": LABEL_MAX, "site": SITE_MAX, "username": USERNAME_MAX, "secret": SECRET_MAX, "note": NOTE_MAX}}

    @callback
    def uses(self, entry_id: str) -> list[str]:
        """What in the house got a field from this entry, by the names those setups go by."""
        found = (self.hass.config_entries.async_get_entry(use["entry_id"]) for use in (self._entries.get(entry_id) or {}).get("used_by") or [])
        return list(dict.fromkeys(entry.title for entry in found if entry))

    def secret(self, entry_id: str | None) -> str:
        """A secret itself. For this box's own use only: nothing that calls this may hand it to a model, a log or an event."""
        return str((self._entries.get(entry_id or "") or {}).get("secret") or "")

    def username(self, entry_id: str | None) -> str:
        return str((self._entries.get(entry_id or "") or {}).get("username") or "")

    @callback
    def for_site(self, host: str) -> list[dict[str, Any]]:
        """The logins and keys kept for this website, or for the one it's a part of (`app.example.com` for `example.com`).
        One that Console kept from a page itself is for the very website that page was on, and no other."""
        host = host_of(host)
        return [self._row(entry) for entry in self._entries.values()
                if entry.get("secret") and entry["kind"] != "note" and part_of(host, host_of(entry.get("site") or ""), bool(entry.get("exact")))]

    def fits_site(self, entry_id: str, host: str) -> bool:
        return any(row["id"] == entry_id for row in self.for_site(host))

    @callback
    def for_app(self, app: str) -> list[dict[str, Any]]:
        """The logins kept for this very app on the house's phone, by the app's own id (`com.example.lights`). A login for
        a maker's website isn't one: an app only says what it's called, and could take any website's name."""
        return [self._row(entry) for entry in self._entries.values() if app and entry.get("app") == app and entry.get("secret")]

    async def keep_login(self, app: str, label: str, username: str, secret: str) -> tuple[dict[str, Any], bool]:
        """A password somebody typed to sign in to an app on the house's phone (phone.py): in place of the one kept for
        that app and that account, or as an entry of its own (as when the account isn't known: it could be another's). The
        entry, and whether it's a new one."""
        same = [row for row in self.for_app(app) if row["username"].lower() == username.strip().lower()]
        if len(same) == 1:
            row, _pushed = await self.change(same[0]["id"], secret=secret)
            return row, False
        taken = {entry["label"] for entry in self._entries.values()}
        name = next(tried for n in range(1, MOST + 2) if (tried := label if n == 1 else f"{label} {n}") not in taken)
        return await self.add(label=name, kind="login", username=username, secret=secret, app=app), True

    def redact(self, text: str) -> str:
        """Words on their way to a model, with any secret kept here taken out. A page can echo what was just filled in.
        Only a secret of `HIDES_FROM` characters or more: a shorter one would blank out ordinary words and numbers."""
        for entry in self._entries.values():
            if len(secret := str(entry.get("secret") or "")) >= HIDES_FROM and secret in text:
                text = text.replace(secret, wording.VAULT_HIDDEN)
        return text

    def hides(self, entry_id: str | None) -> bool:
        """Whether `redact` would take this entry's secret out of a page's words. One it wouldn't is never typed into a
        website by Console (browse.py's fill): the page could say it back, and a model would read it."""
        return len(self.secret(entry_id)) >= HIDES_FROM

    @callback
    def reveal(self, entry_id: str) -> dict[str, Any]:
        """A secret, for the person who tapped to see it. Counted: how often, and when last. Never what."""
        entry = self._entries.get(entry_id)
        if entry is None:
            raise Refused(wording.VAULT_GONE)
        self._kept["shown"], self._kept["shown_at"] = int(self._kept["shown"]) + 1, self.data.now().isoformat()
        self._store.async_delay_save(lambda: self._kept, 60)
        return {"id": entry_id, "secret": entry.get("secret") or "", "note": entry.get("note") or ""}

    # --- changing it -------------------------------------------------------------------------------------

    @staticmethod
    def _clean(label: Any = None, kind: Any = None, site: Any = None, username: Any = None, secret: Any = None, note: Any = None) -> dict[str, Any]:
        """The parts given, each checked against its size. Raises Refused in words."""
        out: dict[str, Any] = {}
        if label is not None:
            out["label"] = re.sub(r"\s+", " ", str(label)).strip()
            if not out["label"] or len(out["label"]) > LABEL_MAX:
                raise Refused(wording.VAULT_NEEDS_NAME)
        if kind is not None:
            if kind not in KINDS:
                raise Refused(wording.VAULT_KIND)
            out["kind"] = kind
        for name, value, most in (("site", site, SITE_MAX), ("username", username, USERNAME_MAX)):
            if value is not None:
                out[name] = (host_of(str(value)) if name == "site" else str(value).strip())
                if len(out[name]) > most:
                    raise Refused(wording.vault_too_long(name))
        for name, value, most in (("secret", secret, SECRET_MAX), ("note", note, NOTE_MAX)):
            if value is not None:
                out[name] = str(value)
                if len(out[name].encode()) > most:
                    raise Refused(wording.vault_too_long(name))
        return out

    async def add(self, *, label: str, kind: str = "key", site: str = "", username: str = "", secret: str = "", note: str = "",
                  made_by: str = PERSON, exact: bool = False, app: str = "") -> dict[str, Any]:
        """Keep something new. An entry with no secret yet is one the person was asked for (`ask`). `exact`: it is for the
        very website named and nothing under it (what `keep` took from a page: nobody chose that name). `app`: it is for
        that app on the house's phone, and only phone.py names one, from the phone itself."""
        self._must_be_open()
        if len(self._entries) >= MOST:
            raise Refused(wording.VAULT_FULL)
        entry = {"id": uuid.uuid4().hex[:12], "used_by": [], "made_by": made_by if made_by in (PERSON, AGENT) else PERSON,
                 "updated_at": self.data.now().isoformat()} | ({"exact": True} if exact else {}) | ({"app": app} if app else {}) | self._clean(label, kind, site, username, secret, note)
        self._entries[entry["id"]] = entry
        await self._save(undo=lambda: self._entries.pop(entry["id"], None))
        return self._row(entry)

    async def change(self, entry_id: str, **parts: Any) -> tuple[dict[str, Any], Pushed | None]:
        """Change some of an entry. When its secret is another one now, what uses it is given the new one (`Pushed`)."""
        self._must_be_open()
        entry = self._entries.get(entry_id)
        if entry is None:
            raise Refused(wording.VAULT_GONE)
        new = self._clean(**{key: value for key, value in parts.items() if value is not None})
        if all(entry.get(key) == value for key, value in new.items()):
            return self._row(entry), None  # the same as before: nothing is written
        before = dict(entry)
        rolled = "secret" in new and new["secret"] != entry.get("secret")
        if "site" in new and new["site"] != entry.get("site"):
            entry.pop("exact", None)  # somebody named the website now
        entry.update(new, updated_at=self.data.now().isoformat())
        await self._save(undo=lambda: self._entries.__setitem__(entry_id, before))
        return self._row(entry), await self.push(entry_id) if rolled and entry.get("used_by") else None

    async def forget(self, entry_id: str) -> bool:
        if (entry := self._entries.pop(entry_id, None)) is None:
            return False
        await self._save(undo=lambda: self._entries.__setitem__(entry_id, entry))
        return True

    async def generate(self, *, label: str, kind: str = "login", site: str = "", username: str = "") -> dict[str, Any]:
        """A new entry with a password made here, which nobody has seen."""
        made = "".join(secrets.choice(_MAKES) for _ in range(MADE_LENGTH))
        return await self.add(label=label, kind=kind if kind in ("login", "key") else "login", site=site, username=username, secret=made, made_by=AGENT)

    async def keep(self, value: str, host: str, into: str | None = None) -> tuple[dict[str, Any], Pushed | None]:
        """What a web page showed (a new key, a token), kept without anyone reading it: in an entry of its own, named by
        this box after the website, or in place of the secret of one that exists (`into`), which is a roll."""
        value = value.strip()
        if not value:
            raise Refused(wording.VAULT_NOTHING_THERE)
        if into:
            return await self.change(into, secret=value)
        site = host_of(host)
        taken = {entry["label"] for entry in self._entries.values()}
        label = next(name for n in range(1, MOST + 2) if (name := wording.vault_kept_label(site, n)) not in taken)
        return await self.add(label=label, kind="key", site=site, secret=value, made_by=AGENT, exact=True), None

    async def used(self, entry_id: str, config_entry_id: str, field: str) -> None:
        """Remember that a setup got one of its fields from here, so a new secret can follow it there."""
        entry = self._entries.get(entry_id)
        use = {"entry_id": config_entry_id, "field": field}
        if entry is None or use in entry.setdefault("used_by", []):
            return
        entry["used_by"] = [*entry["used_by"], use][-USES_MAX:]
        await self._save()

    # --- sealing and keeping -----------------------------------------------------------------------------

    async def _save(self, undo: Any = None) -> None:
        """Seal what there is and write it, now: a change here is a person's own, and rare. Then on to the site."""
        if self._key is None:
            # A box that takes another's place: what the household kept before comes first. Making a new key here would
            # put this box's copy over theirs at the site, so look there once, while it can be asked.
            await self.settle()
            if self._found:
                if undo:
                    undo()
                raise Refused(wording.VAULT_LOCKED)
            self._key = secrets.token_bytes(32)
            await self.hass.async_add_executor_job(_write_key, self._path, self._key)
            self._kept["wrapped"] = self._kept["phrase_at"] = None  # a phrase for an older key opens nothing
        sealed = _seal(self._key, list(self._entries.values()))
        if _size(sealed) > SEALED_MAX:
            if undo:
                undo()
            raise Refused(wording.VAULT_FULL)
        self._kept["sealed"], self._kept["rev"] = sealed, int(self._kept["rev"]) + 1
        await self._store.async_save(self._kept)
        self._soon()

    @callback
    def _soon(self) -> None:
        if self._send is not None:
            self._send()

        async def send(_now: Any) -> None:
            self._send = None
            await self.settle()

        self._send = async_call_later(self.hass, SEND_S, HassJob(send, "console: the vault's sealed copy", cancel_on_shutdown=True))

    # --- Console's site ----------------------------------------------------------------------------------

    async def _site(self, method: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        """One request about this house's sealed copy. (0, {}) when the site can't be asked. Nothing of it is logged."""
        token = self.data.handed("vault")
        if token is None or not self.data.switch("cloud"):
            return 0, {}
        try:
            async with async_get_clientsession(self.hass).request(
                method, f"{self.data.data['site']}/_console/vault", json=body, headers={"Authorization": f"Bearer {token}"},
                timeout=aiohttp.ClientTimeout(total=30), allow_redirects=False,
            ) as answer:
                try:
                    said = await answer.json(content_type=None)  # a refusal says why, and an old number says the site's
                except ValueError:
                    said = None
                return answer.status, said if isinstance(said, dict) else {}
        except (aiohttp.ClientError, TimeoutError):
            return 0, {}

    async def settle(self) -> None:
        """Bring the site's copy up to date, or, on a box with nothing, see whether the site has one to bring back. Called
        a moment after a change and at every handover, so what couldn't be sent goes the next time."""
        if self._kept["owed"]:
            # An erase the site didn't hear goes first, before a copy is looked for or sent. What is there is what this
            # household let go of: looked for, it would come back after a restart, asking for its phrase. And a PUT
            # without a wrapped key would leave the old one in place (protocol/vault.md).
            status, _said = await self._site("DELETE")
            if status != 200:
                return
            self._kept["owed"] = False
            if self._kept["sealed"] is None:
                await self._store.async_remove()  # that one word was all the file held
            else:
                await self._store.async_save(self._kept)
        if self._kept["sealed"] is None:
            if not self._looked and self._key is None:
                status, said = await self._site("GET")
                self._looked = status in (200, 404)
                wrapped = said.get("wrapped") if isinstance(said.get("wrapped"), str) and _size(said["wrapped"]) <= WRAPPED_MAX else None
                if status == 200 and isinstance(said.get("sealed"), str) and 0 < _size(said["sealed"]) <= SEALED_MAX:
                    self._found = {"rev": _number(said.get("rev")), "sealed": said["sealed"], "wrapped": wrapped}
            return
        if self._kept["sent"] >= self._kept["rev"] or self.locked:
            return
        for _ in range(2):
            body = {"v": 1, "rev": self._kept["rev"], "sealed": self._kept["sealed"]} | ({"wrapped": self._kept["wrapped"]} if self._kept["wrapped"] else {})
            status, said = await self._site("PUT", body)
            if status == 200:
                self._kept["sent"] = self._kept["rev"]
                await self._store.async_save(self._kept)
                return
            if status != 409:
                return  # out of reach, or refused: the next handover tries again
            # The site has a later number than this box (a box put back from an older copy): this one is what's true now.
            # Its refusal says which (protocol/vault.md: 409 old_rev, with the number it keeps).
            self._kept["rev"] = max(int(self._kept["rev"]), _number(said.get("rev"))) + 1

    async def phrase(self) -> str:
        """A new recovery phrase, to show once. It's kept nowhere: only the key, wrapped in it, is. An earlier phrase
        stops working."""
        self._must_be_open()
        if self._key is None:
            await self._save()  # an empty vault, so there is a key to wrap
        words = " ".join(secrets.choice(WORDS) for _ in range(PHRASE_WORDS))
        self._kept["wrapped"] = await self.hass.async_add_executor_job(_wrap, self._key, words)
        self._kept["phrase_at"], self._kept["rev"] = self.data.now().isoformat(), int(self._kept["rev"]) + 1
        await self._store.async_save(self._kept)
        self._soon()
        return words

    async def restore(self, phrase: str) -> int:
        """Open what was kept before with its recovery phrase: this box's own sealed blob, or the copy at the site. How
        many entries came back. Raises Refused when the phrase opens neither."""
        said = said_phrase(phrase)
        for source in (self._kept, self._found or {}):
            if not source.get("sealed") or not source.get("wrapped"):
                continue
            key = await self.hass.async_add_executor_job(_unwrap, source["wrapped"], said)
            entries = _open(key, source["sealed"]) if key else None
            if entries is None:
                continue
            await self.hass.async_add_executor_job(_write_key, self._path, key)
            self._key, self._entries = key, {row["id"]: row for row in entries[:MOST]}
            rev = int(source.get("rev") or 0)
            self._kept |= {"sealed": source["sealed"], "wrapped": source["wrapped"], "rev": rev, "sent": rev if source is self._found else self._kept["sent"],
                           "phrase_at": self._kept["phrase_at"] or self.data.now().isoformat()}
            self._found = None
            await self._store.async_save(self._kept)
            return len(self._entries)
        raise Refused(wording.VAULT_WRONG_PHRASE)

    async def async_erase(self) -> int:
        """Forget everything: the entries, the sealed blob, the key, and the copy at Console's site (the data wipe, and
        starting again on a box that can't open what was kept). How many entries went."""
        gone = len(self._entries)
        if self._send is not None:
            self._send()
            self._send = None
        status, _said = await self._site("DELETE")
        there = bool(self._kept["sent"] or self._kept["owed"] or self._found)  # the site has, or may have, a copy
        self._entries, self._key, self._found, self._offers = {}, None, None, {}
        self._looked = True  # whatever the site has was just let go of: there's nothing there to bring back
        self._kept = self._blank()
        await self._store.async_remove()
        if status != 200 and there:
            # Out of reach: it goes before anything new is sent from here. After the data wipe the site drops it with
            # everything else it holds for the household (protocol/vault.md). This is one word in a file, and no key.
            _LOGGER.warning("Console: the sealed copy of the vault at Console's site wasn't erased yet")
            self._kept["owed"] = True
            await self._store.async_save(self._kept)
        await self.hass.async_add_executor_job(_remove_key, self._path)
        return gone

    # --- rolling: a new secret follows the old one to what uses it ---------------------------------------

    async def push(self, entry_id: str) -> Pushed:
        """Give this entry's secret, as it is now, to every setup that got it from here."""
        entry = self._entries.get(entry_id)
        if entry is None:
            return Pushed()
        by_setup: dict[str, dict[str, str]] = {}
        for use in entry.get("used_by") or []:
            by_setup.setdefault(use["entry_id"], {})[use["field"]] = self._value(entry, use["field"])
        updated, failed, gone = [], [], []
        for config_entry_id, fields in by_setup.items():
            config_entry = self.hass.config_entries.async_get_entry(config_entry_id)
            if config_entry is None:
                gone.append(config_entry_id)  # it was removed from the house: nothing uses the secret there any more
                continue
            (updated if await self._reauthenticate(config_entry, fields) else failed).append(config_entry.title)
        if gone:
            entry["used_by"] = [use for use in entry["used_by"] if use["entry_id"] not in gone]
            await self._save()
        return Pushed(tuple(updated), tuple(failed))

    @staticmethod
    def _value(entry: dict[str, Any], field: str) -> str:
        return str(entry.get("username") or "") if takes(field) == "username" else str(entry.get("secret") or "")

    def value_for(self, entry_id: str, field: str, hidden: bool = False) -> str | None:
        """What of an entry goes in a setup's field: its secret where the field is one, its username where the field asks
        for the account, and nothing anywhere else. A secret never goes where it would be shown as a name."""
        entry, what = self._entries.get(entry_id), takes(field, hidden)
        return str(entry.get(what) or "") or None if entry and what else None

    async def _reauthenticate(self, config_entry: ConfigEntry, fields: dict[str, str]) -> bool:
        """Put new values into one setup through its own reauthentication, or else its reconfiguration. Whether it took
        them. Whatever was started and didn't finish is put away again."""
        from .installer import _given, fields_of  # noqa: PLC0415 (it reads this file)

        flows = self.hass.config_entries.flow
        for source in (SOURCE_REAUTH, SOURCE_RECONFIGURE):
            flow_id, asked = None, None
            try:
                if source == SOURCE_REAUTH:
                    # Home Assistant may have asked for the sign-in already, when the old key stopped working: that one
                    # is gone on with, as installer.py's `change` does. A second one would only be told the first is open.
                    asked = next((flow["flow_id"] for flow in flows.async_progress_by_handler(
                        config_entry.domain, match_context={"source": SOURCE_REAUTH, "entry_id": config_entry.entry_id})), None)
                if asked:
                    result = await flows.async_configure(asked)
                else:
                    result = await flows.async_init(
                        config_entry.domain, context={"source": source, "entry_id": config_entry.entry_id, "unique_id": config_entry.unique_id,
                                                      "title_placeholders": {"name": config_entry.title}},
                        data=dict(config_entry.data) if source == SOURCE_REAUTH else None,
                    )
                for _ in range(PAGES):
                    flow_id = result.get("flow_id")
                    if result["type"] is FlowResultType.ABORT:
                        if result.get("reason") in ("reauth_successful", "reconfigure_successful"):
                            return True
                        break
                    if result["type"] is not FlowResultType.FORM or result.get("errors"):
                        break
                    answer: dict[str, Any] = {}
                    for row in fields_of(result.get("data_schema")):
                        name = str(row["name"])
                        if name in fields:
                            answer[name] = fields[name]
                        elif isinstance(config_entry.data.get(name), (str, int, float, bool)):
                            answer[name] = config_entry.data[name]
                        elif (given := _given(row)) is not None:
                            answer[name] = given
                        elif row.get("required"):
                            answer = None  # it asks for something Console doesn't have
                            break
                    if answer is None:
                        break
                    result = await flows.async_configure(flow_id, answer)
            except (FlowError, HomeAssistantError, vol.Invalid):
                pass  # it has no such way in, or it broke: the other is tried
            except Exception:  # noqa: BLE001  (any integration's own code runs in here)
                _LOGGER.warning("Console: %s couldn't be given a new key (its own setup failed)", config_entry.domain)
            if flow_id and flow_id != asked:  # one Home Assistant opened itself stays, for its person (the sign-in screen)
                with contextlib.suppress(FlowError):
                    flows.async_abort(flow_id)
        return False

    # --- the person's own yes, before the agent removes a secret or puts another in its place ----------------

    @callback
    def offer(self, user_id: str, entry_id: str, new: str | None = None) -> None:
        """Remember what this person is about to be asked: forgetting `entry_id`, or, with `new`, replacing its secret
        with the one the entry `new` holds."""
        self._offers[user_id] = (entry_id, new, time.monotonic())

    def roll_refused(self, entry_id: str, new: str) -> str | None:
        """Why the secret of the entry `new` may not take the place of `entry_id`'s, in words safe for a model, or None
        when it may be asked. Only one Console itself made, kept from a website or asked for goes into another entry,
        and only into one for the same website: an agent talked into it could otherwise carry any kept password to an
        entry for a website of its choosing, and sign in there with it."""
        old, fresh = self._entries.get(entry_id), self._entries.get(new)
        if old is None or fresh is None or old is fresh or not fresh.get("secret"):
            return wording.VAULT_GONE
        if fresh.get("made_by") != AGENT:
            return wording.VAULT_ROLL_THEIRS
        if not (host := host_of(old.get("site") or "")) or host != host_of(fresh.get("site") or ""):
            return wording.VAULT_ROLL_OTHER_SITE
        return None

    async def answered(self, user_id: str | None, text: str) -> str | None:
        """What a person said right after Console asked whether to forget something or to replace it: the reply, or None
        when it wasn't an answer to that. Like an add-on's yes (extras.py), it's read from their own words, for that
        one entry, once."""
        entry_id, new, at = self._offers.pop(user_id or "", (None, None, 0.0))
        said = {wording.VAULT_FORGET_YES: True, wording.VAULT_FORGET_NO: False, wording.VAULT_ROLL_YES: True, wording.VAULT_ROLL_NO: False}
        yes = said.get(text, extras.said(text))
        if entry_id is None or time.monotonic() - at > ASKED_S or yes is None:
            return None
        if not yes:
            return wording.VAULT_KEPT
        label = (self.row(entry_id) or {}).get("label")
        if new is None:
            return wording.vault_forgotten(label) if label and await self.forget(entry_id) else wording.VAULT_GONE
        if why := self.roll_refused(entry_id, new):  # asked again now: either may have changed since the question
            return why
        _row, pushed = await self.change(entry_id, secret=self.secret(new))
        await self.forget(new)
        pushed = pushed or await self.push(entry_id)
        return wording.vault_rolled(label, pushed.updated, pushed.failed)


def takes(field: str, hidden: bool = False) -> str | None:
    """Which part of an entry a setup's field takes: "secret", "username", or None for a field that is neither.
    `hidden`: the integration itself asks for it as a password, typed as dots on its own page
    (`installer.asked_as_passwords`), and not merely one whose name sounds like one. Any other field is judged by its
    name alone (`SECRET_NAME`, `SHOWN`), never by the words beside it."""
    name = _CAMEL.sub("_", field)
    if hidden or (SECRET_NAME.search(name) and not SHOWN.search(name)):
        return "secret"
    return "username" if ACCOUNT.search(field) else None


# --- a setup whose adapter says a field's key comes from here (adapters.py) -----------------------------------
# No model is in this at all: the record names the website a key is from, the box finds the one the house keeps for
# it, and it goes into Home Assistant's own setup page.


def reference_for(hass: HomeAssistant, integration: str, field: str, site: str | None) -> str | None:
    """`adapters.vault_reference`: the one key the house keeps for the website an adapter names, as `vault:<id>`, for a
    field of the setup now under way. None, and the person is asked as before, unless all of this holds:

    - the adapter is one Console ships (vetted). One that came from the site is data from outside: it may word the
      question, but it can't name a website and have what the house keeps for it put into a setup of its choosing;
    - the website is the one that record itself names for its key;
    - the field takes a secret (`takes`): the integration asks for it as a password, or its name says it is one. A
      field whose value gets shown never does, whatever the record says;
    - the house keeps exactly one for that website. Never by an entry's name, and never a guess between two."""
    from . import adapters  # noqa: PLC0415 (it reads this file)
    from .installer import asked_as_passwords  # noqa: PLC0415 (it reads this file)

    data = hass.data[DOMAIN]
    record = (found.of(integration, setting_up=True) if (found := adapters.get(hass)) is not None else None) or {}
    named = ((record.get("setup") or {}).get("needs_key") or {}).get("site")
    if record.get("tier") != "vetted" or not site or not named or host_of(site) != host_of(named):
        return None
    working = [setup for setup in data.installer.setups.values() if setup.domain == integration and setup.status == "working"]
    if not working or any(takes(field, field in asked_as_passwords(setup)) != "secret" for setup in working):
        return None
    kept = data.vault.for_site(named)
    if len(kept) != 1:
        return None
    for setup in working:  # so a new key can follow this one there (Installer._finish, Vault.push)
        setup.from_vault[field] = kept[0]["id"]
    return f"vault:{kept[0]['id']}"


def value_of(hass: HomeAssistant, reference: str) -> str | None:
    """`adapters.vault_value`: the secret a reference stands for, for the installer to put into the setup page. Like
    `Vault.secret`, nothing that calls this may hand its answer to a model, a log, an event or the store."""
    return hass.data[DOMAIN].vault.secret(ref(reference)) or None


# --- how a person is asked for a secret ---------------------------------------------------------------------


def ask_by_link(row: dict[str, Any]) -> dict[str, Any]:
    """A button under the reply that opens Console settings on this entry, with only the secret left to type."""
    return {"needs": wording.VAULT_ASKED, "link": f"/console#keys={row['id']}", "label": wording.vault_type_it(row["label"])}


def ask_on_screen(row: dict[str, Any]) -> dict[str, Any]:
    """In Console's own chat, the box to type it in is shown under the reply (screens.py's `secret` screen, the way
    connect.py's `_came_of` shows a setup's question there). What is typed goes to `put_from_screen` and never to a
    model. Anywhere a screen can't be shown (a call, another agent's app), it's the button to the Keys tab."""
    if PATH.get() != PATH_CHAT:
        return ask_by_link(row)
    return {"needs": wording.VAULT_ASKED_HERE, "screen": {
        "show": "secret", "label": row["label"], "title": row["label"], "kind": "key" if row["kind"] == "key" else "password",
        "site": row["site"], "username": row["username"]}}


ASK_WITH = ask_on_screen  # how a person is asked for a secret: this one line


async def put_from_screen(hass: HomeAssistant, *, label: str, kind: str, site: str, username: str, secret: str) -> str:
    """What a person typed on the chat's `secret` screen (screens.connect_vault): into the entry that waits for it, the
    one `ask` made under that name, or else the one entry that goes by that name (a new key for it, which follows to
    what uses it), or else a new one. The id it's kept under. Any refusal is a HomeAssistantError, as screens.py expects."""
    vault: Vault = hass.data[DOMAIN].vault
    named = [entry for entry in vault._entries.values() if entry["label"] == label.strip() and entry["kind"] != "note"]  # noqa: SLF001
    waiting = [entry for entry in named if not entry.get("secret")]
    try:
        if into := (waiting[-1] if waiting else named[0] if len(named) == 1 else None):
            row, _pushed = await vault.change(into["id"], secret=secret)
        else:
            row = await vault.add(label=label, kind="key" if kind == "key" else "login", site=site, username=username, secret=secret)
    except Refused as refused:
        raise HomeAssistantError(str(refused)) from None
    return row["id"]


# --- the agent's tool -----------------------------------------------------------------------------------------


class VaultTool(llm.Tool):
    """The house's keys, for Console's own agent. It gets ids and labels, and never a secret."""

    integration = DOMAIN
    name = "vault"
    title = "Keys and passwords"
    description = (
        "The house's keys, passwords and notes, kept sealed on the box. You never see a secret and never ask for one in "
        "words: you see id, label, kind, site and username, and write vault:<id> where a value goes (connect's fill; "
        "browse signs in with what's kept for a website by itself, and phone with what's kept for an app). op=list shows them. op=ask when something needs a "
        "key or password the person has: give label, kind (login, key or note), and site and username if you know them; "
        "Console shows where to type it under your reply (a screen in the chat, a button anywhere else), so say in one "
        "sentence what it's for, and use the id it gives you once they say it's done. op=generate makes a new password nobody has seen (label, site, username), "
        "for an account Console is creating. op=forget (id) removes one: Console asks the person itself, so add nothing. "
        "op=roll (id) after a key was replaced: gives the entry's secret to everything in the house that uses it and "
        "says what couldn't be updated. With from=vault:<other id> the secret of that other entry (one browse just kept, "
        "or one you made or asked for, for the same website) takes the place of this one's and the other is removed: "
        "Console asks the person itself first, so add nothing and stop there."
    )
    parameters = vol.Schema(
        {
            vol.Required("op", description="list, ask, generate, forget or roll"): vol.In(["list", "ask", "generate", "forget", "roll"]),
            vol.Optional("id", description="for forget and roll: an entry's id, or vault:<id>"): str,
            vol.Optional("label", description="for ask and generate: what it is, in a few words, e.g. Spotify login"): str,
            vol.Optional("kind", description="login, key or note"): vol.In(list(KINDS)),
            vol.Optional("site", description="the website it's for, e.g. spotify.com"): str,
            vol.Optional("username", description="the account's username or email, if known"): str,
            vol.Optional("from", description="for roll: vault:<id> of the entry that holds the new secret"): str,
        }
    )
    annotations = llm.ToolAnnotations(read_only=False, destructive=True, idempotent=False, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        args = dict(tool_input.tool_args or {})
        user_id = llm_context.context.user_id if llm_context.context else None
        user = await hass.auth.async_get_user(user_id) if user_id else None
        if not (user and user.is_admin and user.is_active):
            return llm.ToolResult(data={"error": wording.VAULT_ADMINS}, error=False)
        vault: Vault = hass.data[DOMAIN].vault
        try:
            return llm.ToolResult(data=await self._do(vault, args, user_id), error=False)
        except Refused as refused:
            return llm.ToolResult(data={"ok": False, "why": str(refused)}, error=False)

    @staticmethod
    async def _do(vault: Vault, args: dict[str, Any], user_id: str) -> dict[str, Any]:
        op, entry_id = args["op"], ref(f"vault:{str(args.get('id') or '').removeprefix('vault:')}")
        if op == "list":
            return {"entries": vault.rows(), "use": "write vault:<id> where its value goes"} | ({"locked": wording.VAULT_LOCKED} if vault.locked else {})
        if op in ("ask", "generate"):
            parts = {"label": str(args.get("label") or ""), "kind": args.get("kind") or ("key" if op == "ask" else "login"),
                     "site": str(args.get("site") or ""), "username": str(args.get("username") or "")}
            if op == "generate":
                return {"ok": True, "made": await vault.generate(**parts), "note": "its password is in the vault; nobody has seen it"}
            row = await vault.add(**parts, made_by=AGENT)
            return {"ok": True, "status": "needs_person", "entry": row} | ASK_WITH(row)
        row = vault.row(entry_id)
        if row is None:
            return {"ok": False, "why": wording.VAULT_GONE}
        if op == "forget":
            vault.offer(user_id, entry_id)
            return {"ok": True, "status": "ask_first", "ask": wording.vault_forget_ask(row["label"], vault.uses(entry_id)),
                    "choices": [wording.VAULT_FORGET_YES, wording.VAULT_FORGET_NO]}
        if args.get("from") is not None:  # roll, with the new secret waiting in another entry: the person's own yes first
            other = ref(args["from"]) or ""
            if why := vault.roll_refused(entry_id, other):
                return {"ok": False, "why": why}
            vault.offer(user_id, entry_id, other)
            return {"ok": True, "status": "ask_first", "ask": wording.vault_roll_ask(row["label"], vault.row(other)["label"], vault.uses(entry_id)),
                    "choices": [wording.VAULT_ROLL_YES, wording.VAULT_ROLL_NO]}
        return {"ok": True, "entry": row} | _pushed(await vault.push(entry_id))  # nothing kept changes: what uses it is given it again


def _pushed(pushed: Pushed) -> dict[str, Any]:
    """What became of a new key, for the agent. Where a screen can be shown, what couldn't be updated has one: its own
    sign-in, asked in the chat (screens.py, installer.py's `change`), which the person fills in."""
    return pushed.view() | ({"next": wording.VAULT_PUSH_SCREEN} if pushed.failed and PATH.get() == PATH_CHAT else {})


# --- Console settings: the Keys tab (www/console-keys.js). Administrators only. --------------------------------
#
# Whatever carries a secret or the recovery phrase, either way, goes over a web request of its own (`VaultView`) and not
# over Home Assistant's websocket: that one writes every message to the log when someone turns its debugging on.


def _vault(hass: HomeAssistant) -> Vault:
    return hass.data[DOMAIN].vault


@websocket_api.websocket_command({vol.Required("type"): "console/vault"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_vault(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _vault(hass).settle()  # a new box learns here whether there's something to bring back
    connection.send_result(msg["id"], _vault(hass).listing())


@websocket_api.websocket_command({vol.Required("type"): "console/vault/forget", vol.Required("entry"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_vault_forget(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], {"forgotten": await _vault(hass).forget(msg["entry"])})


@websocket_api.websocket_command({vol.Required("type"): "console/vault/start_over", vol.Required("confirm"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_vault_start_over(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """On a box that can't open what was kept, and whose people have lost the phrase: let it go, and begin again."""
    if msg["confirm"].strip().lower() != wording.VAULT_START_OVER_WORDS or not _vault(hass).locked:
        return connection.send_error(msg["id"], "refused", wording.VAULT_START_OVER_TYPE)
    await _vault(hass).async_erase()
    connection.send_result(msg["id"], {"ok": True})


_PARTS = ("label", "kind", "site", "username", "secret", "note")


class VaultView(HomeAssistantView):
    """Adding, changing and showing an entry, and the recovery phrase: `{"do": ...}` with what it needs. The only way a
    secret leaves the vault for a person is `show`, to the administrator who tapped, and it's counted."""

    url = "/api/console/vault"
    name = "api:console:vault"

    async def post(self, request: web.Request) -> web.Response:
        if not request["hass_user"].is_admin:
            return self.json_message(wording.VAULT_ADMINS, 403)
        try:
            asked = await request.json()
        except ValueError:
            asked = None
        if not isinstance(asked, dict):
            return self.json_message("That wasn't understood.", 400)
        vault, do = _vault(request.app["hass"]), asked.get("do")
        parts = {key: asked[key] for key in _PARTS if isinstance(asked.get(key), str)}
        try:
            if do == "add":
                return self.json({"entry": await vault.add(**{"label": ""} | parts)})
            if do == "change":
                row, pushed = await vault.change(str(asked.get("entry") or ""), **parts)
                return self.json({"entry": row} | ({"pushed": pushed.view()} if pushed else {}))
            if do == "show":
                return self.json(vault.reveal(str(asked.get("entry") or "")))
            if do == "phrase":
                return self.json({"phrase": await vault.phrase()})
            if do == "restore":
                return self.json({"restored": await vault.restore(str(asked.get("phrase") or ""))})
        except Refused as refused:
            return self.json_message(str(refused), 400)
        return self.json_message("That wasn't understood.", 400)


@callback
def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_vault, ws_vault_forget, ws_vault_start_over):
        websocket_api.async_register_command(hass, command)
    hass.http.register_view(VaultView())
