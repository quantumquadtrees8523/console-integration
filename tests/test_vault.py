"""The house's keys: sealed on the box, a size on everything, and never in front of a model."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
import json
import logging
from pathlib import Path
import re
import secrets
import stat

import probatio as vol
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockModule, MockUser, mock_config_flow, mock_integration, mock_platform

from homeassistant import config_entries
from homeassistant.components import conversation
from homeassistant.core import Context

from custom_components.console import metrics, vault, wipe, wording
from custom_components.console.const import DOMAIN, PATH_CHAT
from custom_components.console.vault import Refused, Vault

from . import test_kept
from .conftest import link
from .test_harness import relay  # noqa: F401 (a fixture: a stand-in for the relay's socket)
from .test_installer import pretend, run  # noqa: F401 (a fixture)

SITE = "https://console.example"
AT_SITE = f"{SITE}/_console/vault"


def made() -> str:
    """A secret nobody wrote down: a new one each run, so none is in this file."""
    return "S3c-" + secrets.token_urlsafe(18)


def handed(console, *what: str) -> None:
    """The relay's handover, with the tokens named."""
    until = (datetime.now(UTC) + timedelta(hours=6)).isoformat()
    link(console)
    console.data["site"] = SITE
    for name in what:
        console.data[name] = {"token": f"{name}-token", "expires_at": until}


def everywhere(hass_storage, *more) -> str:
    return json.dumps(hass_storage, default=str) + "".join(json.dumps(one, default=str) for one in more)


@pytest.fixture
async def admin(hass, console):
    return MockUser(is_owner=False, groups=[(await hass.auth.async_get_group("system-admin"))]).add_to_hass(hass)


async def chat(hass, user, text: str, room: str = "keys-1", path: str = PATH_CHAT) -> str:
    context = Context(user_id=user.id)
    hass.data[DOMAIN].via[context.id] = path
    said = await conversation.async_converse(hass, text, room, context, agent_id="conversation.console")
    return said.response.speech["plain"]["speech"]


def told(model, call: int) -> dict:
    """What a tool answered, as the model read it on its next call."""
    got = json.loads(model.calls[call]["messages"][-1]["content"])
    return got["data"] if set(got) == {"data", "error"} else got


async def keys(hass_client, token: str | None = None, **asked) -> tuple[int, dict]:
    """The Keys tab's own request, for whatever carries a secret."""
    client = await hass_client(token) if token else await hass_client()
    answer = await client.post("/api/console/vault", json=asked)
    return answer.status, await answer.json()


async def ws(hass, hass_ws_client, message: dict, token: str | None = None) -> dict:
    client = await hass_ws_client(hass, token) if token else await hass_ws_client(hass)
    await client.send_json({"id": 1, **message})
    return await client.receive_json()


# --- on the box -------------------------------------------------------------------------------------------------


async def test_what_is_kept_is_sealed_and_a_copy_of_storage_alone_does_not_open_it(hass, console, hass_storage, caplog):
    caplog.set_level(logging.DEBUG)
    secret, note = made(), "the side door " + made()
    row = await console.vault.add(label="Spotify login", kind="login", site="https://www.Spotify.com/account", username="sam@example.com", secret=secret, note=note)
    assert row == {"id": row["id"], "label": "Spotify login", "kind": "login", "site": "spotify.com", "username": "sam@example.com"}
    assert console.vault.rows() == [row] and console.vault.secret(row["id"]) == secret
    # Nothing readable is in .storage, in Console's own store, in a log, or in what a model or a screen is given.
    assert secret not in everywhere(hass_storage, console.vault.rows(), console.vault.listing(), console.data) + caplog.text
    assert note not in everywhere(hass_storage, console.vault.listing()) and "sam@example.com" not in json.dumps(hass_storage["console_vault"])
    # The key is a file of its own, outside .storage, that only Home Assistant's user can read.
    key = Path(hass.config.path(vault.KEY_FILE))
    assert ".storage" not in key.parts and stat.S_IMODE(key.stat().st_mode) == 0o600 and stat.S_IMODE(key.parent.stat().st_mode) == 0o700
    assert len(base64.b64decode(key.read_text())) == 32

    # After a restart it's all there again.
    again = Vault(hass, console)
    await again.async_load()
    assert again.rows() == [row] and again.secret(row["id"]) == secret and not again.locked

    # A copy of .storage on a box without the key file: it knows there are keys, and can't read one.
    key.unlink()
    stolen = Vault(hass, console)
    await stolen.async_load()
    assert stolen.locked and stolen.rows() == [] and stolen.secret(row["id"]) == ""
    with pytest.raises(Refused, match="locked"):
        await stolen.add(label="Another", secret="x")
    assert not key.exists(), "and it never makes a new key over what it can't open"


async def test_a_login_is_for_its_own_website_and_the_parts_of_it(hass, console):
    """Where a kept password may be put (browse.py's fill): the website it's kept for, never one that only ends the same."""
    secret = made()
    for site in ("https://www.volta.com/login", "co.uk", "com", "github.io", "192.0.2.7", "nas.lan", "bücher.de"):
        await console.vault.add(label=f"At {site}", kind="login", site=site, username="sam", secret=secret)
    at = lambda host: [row["label"] for row in console.vault.for_site(host)]  # noqa: E731
    assert at("volta.com") == at("app.volta.com") == at("a.b.volta.com") == at("WWW.Volta.Com") == ["At https://www.volta.com/login"]
    assert at("evilvolta.com") == at("volta.com.evil.com") == at("org") == at("") == []
    assert at("shop.co.uk") == at("anything.com") == at("someone.github.io") == at("7.192.0.2.7") == []
    assert at("co.uk") == ["At co.uk"] and at("192.0.2.7") == ["At 192.0.2.7"], "only that very name"
    # A name whose ending isn't a known one (a box on the home network, a typing mistake): that very name too.
    assert at("nas.lan") == ["At nas.lan"] and at("files.nas.lan") == []
    # A name in another alphabet is the same website however it is written.
    assert at("xn--bcher-kva.de") == at("shop.bücher.de") == ["At bücher.de"]
    note = await console.vault.add(label="A note", kind="note", note="for volta.com")
    waiting = await console.vault.add(label="Not typed yet", kind="login", site="volta.com")
    assert not console.vault.fits_site(note["id"], "volta.com") and not console.vault.fits_site(waiting["id"], "volta.com")


SHARED = ("duckdns.org", "wordpress.com", "azurewebsites.net", "workers.dev", "gitlab.io", "synology.me", "ui.nabu.casa", "myshopify.com",
          "s3.amazonaws.com", "cloudfront.net", "ngrok.io", "firebaseapp.com", "glitch.me", "onrender.com", "fly.dev", "tumblr.com",
          "co.uk", "com.au", "github.io", "pages.dev", "web.app", "vercel.app", "netlify.app", "herokuapp.com", "blogspot.com")  # fmt: skip


async def test_a_login_kept_for_a_name_strangers_share_is_not_for_the_strangers(hass, console):
    """duckdns.org is thousands of unrelated houses. What is kept for a name like that is for that very name."""
    for kept in SHARED:
        assert vault.shared(kept) and not vault.part_of(f"evil.{kept}", kept) and vault.part_of(kept, kept), kept
    mine = await console.vault.add(label="DuckDNS", kind="login", site="duckdns.org", username="sam", secret=made())
    assert console.vault.for_site("duckdns.org") == [mine] and console.vault.for_site("evil-stranger.duckdns.org") == []
    assert not console.vault.fits_site(mine["id"], "evil-stranger.duckdns.org")
    # Somebody's own name under one of those is theirs, and so is what is under it.
    house = await console.vault.add(label="Our house", kind="login", site="ourhouse.duckdns.org", username="sam", secret=made())
    assert console.vault.for_site("cameras.ourhouse.duckdns.org") == [house] and console.vault.for_site("theirhouse.duckdns.org") == []
    # And what is kept for a company's own website doesn't reach across one of its shared names to a stranger's page.
    cloud = await console.vault.add(label="Nabu Casa", kind="login", site="nabu.casa", username="sam", secret=made())
    assert console.vault.for_site("account.nabu.casa") == [] and console.vault.for_site("abcdef.ui.nabu.casa") == []
    assert console.vault.for_site("nabu.casa") == [cloud]
    assert not vault.part_of("evil.s3.amazonaws.com", "amazonaws.com") and not vault.part_of("x.compute.amazonaws.com", "amazonaws.com")
    # Rules with a star: every name directly under `ck` is shared, but for the one the list excepts.
    assert vault.shared("anything.ck") and not vault.shared("www.ck") and vault.part_of("shop.www.ck", "www.ck")

    # What Console kept from a page itself is for the website that page was on. Nobody chose that name, so nothing under
    # it is taken for the same owner's, until a person says which website it is for.
    row, _ = await console.vault.keep(made(), "developer.volta.com")
    assert console.vault.for_site("developer.volta.com") == [row] and console.vault.for_site("evil.developer.volta.com") == []
    await console.vault.change(row["id"], site="volta.com")
    assert console.vault.fits_site(row["id"], "developer.volta.com")


def test_until_the_list_is_read_every_name_is_taken_for_a_shared_one(monkeypatch):
    monkeypatch.setattr(vault, "_shared", None)
    assert vault.shared("volta.com") and vault.part_of("volta.com", "volta.com") and not vault.part_of("app.volta.com", "volta.com")
    monkeypatch.undo()
    rules = vault.read_shared()
    assert 9000 < len(rules) < 20000 and "co.uk" in rules and "github.io" in rules and all(name.isascii() for name in rules)
    assert vault.SHARED_FILE.stat().st_size < 200_000, "the box is small: this file has a size"


async def test_it_is_written_when_something_changed_and_never_otherwise(hass, console):
    row = await console.vault.add(label="Router", kind="login", site="192.168.1.1", username="admin", secret=made())
    wrote = console.vault._kept["rev"]
    same, pushed = await console.vault.change(row["id"], label="Router", username="admin")
    assert same == row and pushed is None and console.vault._kept["rev"] == wrote
    console.vault.rows(), console.vault.listing(), console.vault.for_site("192.168.1.1"), console.vault.redact("nothing")
    assert console.vault._kept["rev"] == wrote, "reading it writes nothing"
    await console.vault.change(row["id"], label="The router")
    assert console.vault._kept["rev"] == wrote + 1 and console.vault.row(row["id"])["label"] == "The router"
    assert not await console.vault.forget("nothing-by-this-id") and console.vault._kept["rev"] == wrote + 1


async def test_everything_has_a_size_and_a_full_vault_says_so(hass, console):
    """The box is small: at most 200 entries, each part with a cap, and the sealed blob never bigger than the site takes."""
    for bad in ({"label": ""}, {"label": "x" * (vault.LABEL_MAX + 1)}, {"label": "ok", "kind": "card"}, {"label": "ok", "site": "s" * (vault.SITE_MAX + 1)},
                {"label": "ok", "username": "u" * (vault.USERNAME_MAX + 1)}, {"label": "ok", "secret": "é" * (vault.SECRET_MAX // 2 + 1)},
                {"label": "ok", "note": "n" * (vault.NOTE_MAX + 1)}):
        with pytest.raises(Refused):
            await console.vault.add(**bad)
    assert console.vault.rows() == [] and console.vault._kept["sealed"] is None

    # As big as entries get: it fills up by size long before 200, says so in words, and keeps what it has.
    big, kept = "k" * vault.SECRET_MAX, 0
    with pytest.raises(Refused) as full:
        for n in range(vault.MOST):
            await console.vault.add(label=f"Big {n}", secret=big, note="n" * vault.NOTE_MAX)
            kept += 1
    assert str(full.value) == wording.VAULT_FULL and 20 < kept < vault.MOST
    assert len(console.vault.rows()) == kept and len(base64.b64decode(console.vault._kept["sealed"], validate=True)) <= vault.SEALED_MAX
    again = Vault(hass, console)
    await again.async_load()
    assert len(again.rows()) == kept

    # Small ones: the 200th is kept and the 201st isn't.
    for row in console.vault.rows():
        await console.vault.forget(row["id"])
    for n in range(vault.MOST):
        await console.vault.add(label=f"Key {n}", secret=f"s{n}")
    with pytest.raises(Refused, match="up to 200"):
        await console.vault.add(label="One too many", secret="s")
    assert len(console.vault.rows()) == vault.MOST and len(console.vault._kept["sealed"]) <= vault.SEALED_MAX
    # What uses an entry is capped too: the newest push out the oldest.
    first = console.vault.rows()[0]["id"]
    for n in range(vault.USES_MAX + 5):
        await console.vault.used(first, f"setup-{n}", "api_key")
    assert len(console.vault._entries[first]["used_by"]) == vault.USES_MAX


async def test_the_recovery_phrase_is_shown_once_and_kept_nowhere(hass, console, hass_storage, caplog):
    caplog.set_level(logging.DEBUG)
    await console.vault.add(label="Wi-Fi", kind="note", note="upstairs")
    words = await console.vault.phrase()
    assert len(words.split()) == vault.PHRASE_WORDS and set(words.split()) <= set(vault.WORDS)
    assert words not in everywhere(hass_storage, console.vault.listing(), console.data) + caplog.text
    assert not any(word in json.dumps(hass_storage["console_vault"]) for word in words.split() if len(word) > 5)
    assert console.vault.listing()["phrase_at"] and console.vault._kept["wrapped"]
    # However it's typed back, it opens the key; anything else doesn't.
    wrapped = console.vault._kept["wrapped"]
    assert vault._unwrap(wrapped, vault.said_phrase(f"  {words.upper().replace(' ', ', ')}. ")) == console.vault._key
    assert vault._unwrap(wrapped, vault.said_phrase(words + " acorn")) is None
    # A new phrase replaces it: the old one opens nothing any more.
    newer = await console.vault.phrase()
    assert newer != words and vault._unwrap(console.vault._kept["wrapped"], words) is None


# --- Console's site: a sealed copy it can't open ------------------------------------------------------------------


async def test_the_sealed_copy_goes_to_the_site_with_the_vault_token_whenever_it_changed(hass, console, aioclient_mock, hass_client, caplog):
    caplog.set_level(logging.DEBUG)
    secret = made()
    await console.vault.add(label="Hue", secret=secret)
    await console.vault.settle()
    assert aioclient_mock.mock_calls == [], "no token from the relay yet: nothing goes anywhere"

    # The handover brings the token, and what was owed goes by itself.
    aioclient_mock.put(AT_SITE, json={"ok": True, "rev": 1})
    until = (datetime.now(UTC) + timedelta(hours=6)).isoformat()
    handover = {"inference": {"base_url": "https://openrouter.ai/api/v1", "key": "k", "expires_at": until}, "plan": {"tier": "free", "tier_name": "Free", "cap_usd": 1.0},
                "site": SITE, "vault": {"token": "vault-token", "expires_at": until}}
    assert (await (await hass_client()).post("/api/console/relay/config", json=handover)).status == 200
    await hass.async_block_till_done()
    method, url, body, headers = aioclient_mock.mock_calls[0]
    assert (method, str(url)) == ("PUT", AT_SITE) and headers["Authorization"] == "Bearer vault-token"
    assert set(body) == {"v", "rev", "sealed"} and body["v"] == 1 and body["rev"] == 1 and len(body["sealed"]) <= vault.SEALED_MAX
    assert secret not in json.dumps(body) and "Hue" not in json.dumps(body) and secret.encode() not in base64.b64decode(body["sealed"])
    assert console.vault.listing()["at_site"] is True

    # Nothing changed, so nothing is sent again. A phrase goes along once there is one.
    await console.vault.settle()
    assert len(aioclient_mock.mock_calls) == 1
    words = await console.vault.phrase()
    await console.vault.settle()
    body = aioclient_mock.mock_calls[-1][2]
    assert body["rev"] == 2 and body["wrapped"] and words not in json.dumps(body)

    # The site has a later number (this box was put back from an older copy): this box's is what's true now.
    aioclient_mock.clear_requests()
    answers = iter([409, 200])

    async def put(method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

        status = next(answers)
        return AiohttpClientMockResponse(method, url, status=status, json={"ok": True, "rev": 10} if status == 200 else {"ok": False, "reason": "old_rev", "rev": 9})

    aioclient_mock.put(AT_SITE, side_effect=put)
    await console.vault.change(console.vault.rows()[0]["id"], label="Hue bridge")
    await console.vault.settle()
    sent = [call[2]["rev"] for call in aioclient_mock.mock_calls if call[0] == "PUT"]
    assert sent == [3, 10] and console.vault.listing()["at_site"] is True
    assert secret not in caplog.text


async def test_a_box_with_nothing_brings_them_back_from_the_site_with_the_phrase(hass, console, aioclient_mock, hass_storage):
    secret = made()
    row = await console.vault.add(label="Garage camera", kind="login", site="cam.example", username="home", secret=secret)
    words = await console.vault.phrase()
    at_site = {"rev": console.vault._kept["rev"], "sealed": console.vault._kept["sealed"], "wrapped": console.vault._kept["wrapped"]}

    # A new box: no store, no key file. It asks the site once, and can't open what it finds.
    Path(hass.config.path(vault.KEY_FILE)).unlink()
    hass_storage.pop("console_vault")
    handed(console, "vault")
    aioclient_mock.get(AT_SITE, json=at_site)
    new = Vault(hass, console)
    await new.async_load()
    assert not new.locked and new.rows() == []
    await new.settle()
    await new.settle()
    assert [call[0] for call in aioclient_mock.mock_calls] == ["GET"] and aioclient_mock.mock_calls[0][3]["Authorization"] == "Bearer vault-token"
    assert new.locked and new.rows() == [] and new.listing()["locked"] is True
    with pytest.raises(Refused):
        await new.add(label="Something new", secret="x")
    with pytest.raises(Refused, match="doesn't open"):
        await new.restore("acorn " * 12)
    assert new.locked and not Path(hass.config.path(vault.KEY_FILE)).exists()

    # The phrase, typed however, brings everything back, and the box has a key file again.
    assert await new.restore(words.title().replace(" ", "  ")) == 1
    assert not new.locked and new.rows() == [row] and new.secret(row["id"]) == secret
    assert stat.S_IMODE(Path(hass.config.path(vault.KEY_FILE)).stat().st_mode) == 0o600
    assert secret not in json.dumps(hass_storage) and words not in json.dumps(hass_storage)
    await new.settle()
    assert [call[0] for call in aioclient_mock.mock_calls] == ["GET"], "the site already has exactly this"


async def test_a_box_with_nothing_and_no_copy_at_the_site_just_starts(hass, console, aioclient_mock):
    handed(console, "vault")
    aioclient_mock.get(AT_SITE, status=404)
    await console.vault.settle()
    assert not console.vault.locked
    aioclient_mock.put(AT_SITE, json={"ok": True})
    await console.vault.add(label="First", secret=made())
    await console.vault.settle()
    assert [call[0] for call in aioclient_mock.mock_calls] == ["GET", "PUT"]


async def test_a_box_that_takes_anothers_place_looks_before_it_makes_a_key_of_its_own(hass, console, aioclient_mock):
    """Otherwise the first thing kept on the new box would go over the household's old copy at the site."""
    handed(console, "vault")
    aioclient_mock.get(AT_SITE, json={"rev": 7, "sealed": base64.b64encode(b"sealed by the box before").decode(), "wrapped": base64.b64encode(b"w" * 76).decode()})
    with pytest.raises(Refused) as locked:
        await console.vault.add(label="First on the new box", secret=made())
    assert str(locked.value) == wording.VAULT_LOCKED and console.vault.locked and console.vault.rows() == []
    with pytest.raises(Refused):
        await console.vault.phrase()
    assert [call[0] for call in aioclient_mock.mock_calls] == ["GET"], "asked once, and nothing was sent over it"
    assert not Path(hass.config.path(vault.KEY_FILE)).exists()


async def test_a_copy_that_could_not_be_erased_goes_before_a_new_one_is_sent(hass, console, aioclient_mock, hass_storage):
    """A PUT with no wrapped key leaves the site's old one in place (protocol/vault.md), and it would open nothing."""
    handed(console, "vault")
    aioclient_mock.get(AT_SITE, status=404)
    aioclient_mock.put(AT_SITE, json={"ok": True, "rev": 1})
    await console.vault.add(label="Before", secret=made())
    await console.vault.settle()
    aioclient_mock.delete(AT_SITE, status=502, text="<html>")  # the site is out of reach while it's erased here
    assert await console.vault.async_erase() == 1
    assert hass_storage["console_vault"]["data"] == vault.Vault._blank() | {"owed": True}, "one word, and nothing else"

    aioclient_mock.clear_requests()
    aioclient_mock.delete(AT_SITE, status=502, text="<html>")
    aioclient_mock.put(AT_SITE, json={"ok": True, "rev": 1})
    await console.vault.add(label="After", secret=made())
    await console.vault.settle()
    assert {call[0] for call in aioclient_mock.mock_calls} == {"DELETE"} and not console.vault.listing()["at_site"], "not sent over the old one, nor looked for"
    aioclient_mock.clear_requests()
    aioclient_mock.delete(AT_SITE, json={"ok": True})
    aioclient_mock.put(AT_SITE, json={"ok": True, "rev": 1})
    await console.vault.settle()
    assert [call[0] for call in aioclient_mock.mock_calls] == ["DELETE", "PUT"] and console.vault.listing()["at_site"] is True
    # A box that never sent anything owes nothing, and leaves no file behind.
    await console.vault.async_erase()
    assert "console_vault" not in hass_storage


async def test_an_erase_the_site_did_not_hear_is_sent_again_before_anything_is_looked_for(hass, console, aioclient_mock, hass_storage):
    """Otherwise a box that restarted would find the copy it let go of, and offer it back for its recovery phrase."""
    handed(console, "vault")
    aioclient_mock.get(AT_SITE, status=404)
    aioclient_mock.put(AT_SITE, json={"ok": True, "rev": 1})
    await console.vault.add(label="Before", secret=made())
    await console.vault.phrase()
    await console.vault.settle()
    sent = [call for call in aioclient_mock.mock_calls if call[0] == "PUT"][-1][2]
    aioclient_mock.clear_requests()
    aioclient_mock.delete(AT_SITE, status=502, text="<html>")
    assert await console.vault.async_erase() == 1 and hass_storage["console_vault"]["data"]["owed"] is True

    # The box restarts, and the site still can't be reached: it isn't asked what it has, so nothing comes back.
    aioclient_mock.clear_requests()
    aioclient_mock.get(AT_SITE, json={"v": 1, "rev": sent["rev"], "sealed": sent["sealed"], "wrapped": sent["wrapped"]})
    aioclient_mock.delete(AT_SITE, status=502, text="<html>")
    again = Vault(hass, console)
    await again.async_load()
    await again.settle()
    assert [call[0] for call in aioclient_mock.mock_calls] == ["DELETE"] and not again.locked and hass_storage["console_vault"]["data"]["owed"] is True

    # The site is back: the erase goes first, and what it then has is nothing.
    aioclient_mock.clear_requests()
    aioclient_mock.get(AT_SITE, status=404)
    aioclient_mock.delete(AT_SITE, json={"ok": True})
    await again.settle()
    await again.settle()
    assert [call[0] for call in aioclient_mock.mock_calls] == ["DELETE", "GET"] and not again.locked and again.listing()["entries"] == []
    assert "console_vault" not in hass_storage, "the one word it kept is gone with the debt"
    with pytest.raises(Refused):
        await again.restore("one two three four five six seven eight nine ten eleven twelve")


async def test_erasing_console_data_erases_the_keys_here_and_at_the_site(hass, console, aioclient_mock, hass_storage):
    handed(console, "vault")
    aioclient_mock.get(AT_SITE, status=404, json={"ok": False, "reason": "none"})
    aioclient_mock.put(AT_SITE, json={"ok": True})
    aioclient_mock.delete(AT_SITE, json={"ok": True})
    secret = made()
    await console.vault.add(label="Alarm code", kind="note", note=secret)
    await console.vault.phrase()
    await console.vault.settle()
    key = Path(hass.config.path(vault.KEY_FILE))
    assert key.exists() and "console_vault" in hass_storage

    done = await wipe.erase_data(hass, wipe.WORDS_DATA)
    assert done["erased"]["keys"] == 1
    assert console.vault.rows() == [] and not console.vault.locked and not key.exists() and not key.parent.exists()
    assert "console_vault" not in hass_storage
    erased = [call for call in aioclient_mock.mock_calls if call[0] == "DELETE"]
    assert len(erased) == 1 and str(erased[0][1]) == AT_SITE and erased[0][3]["Authorization"] == "Bearer vault-token"
    # And a vault started after that has a key of its own: the old phrase and the old copy are worth nothing.
    await console.vault.add(label="New", secret="n")
    assert console.vault._kept["wrapped"] is None and console.vault._kept["rev"] == 1


# --- the agent: labels and ids, never a value -----------------------------------------------------------------------


async def test_console_says_of_itself_that_it_keeps_keys_and_never_says_one(hass, console, admin):
    """Owner, 2026-12-30: the person is not technical and never needs to be; nobody is told to look something up or copy a key."""
    from custom_components.console import about
    from custom_components.console import conversation as own

    link(console)
    facts = await about.facts(hass, admin.id)
    assert any("(vault)" in line and "without ever seeing it" in line for line in facts["this_chat_can"])
    assert any("(search)" in line for line in facts["this_chat_can"])
    assert not any("signs in themselves" in line or "see or handle" in line for line in facts["this_chat_cannot"])
    assert "sealed copy" in facts["what_is_kept"] and "Exa" in facts["what_is_kept"]
    for said in ("not technical and never needs to be", "never tell anyone to\nlook something up, open a settings page, find an address or copy a key",
                 "you never see one and never say one", "search the web first"):
        assert said in own.PROMPT, said
    assert len(own.PROMPT) < 2600, "and the prompt stays short: every request reads all of it"


async def test_the_agent_sees_what_is_kept_and_never_a_secret(hass, console, model, admin, hass_storage, caplog):
    caplog.set_level(logging.DEBUG)
    handed(console)
    secret = made()
    kept = await console.vault.add(label="Spotify login", kind="login", site="spotify.com", username="sam@example.com", secret=secret, note="family plan " + secret)
    model.call_tool("console__vault", {"op": "list"})
    model.call_tool("console__vault", {"op": "generate", "label": "Garden camera login", "site": "cam.example", "username": "home"}, "call_2")
    model.say("You have a Spotify login, and I made a new one for the garden camera. [[status]]")
    reply = await chat(hass, admin, "what keys and passwords does the house have, and make a new password for the garden camera account")
    assert reply.startswith("You have a Spotify login")
    listed = told(model, 1)
    assert listed["entries"] == [kept] and set(kept) == {"id", "label", "kind", "site", "username"}
    made_one = told(model, 2)["made"]
    new = console.vault.secret(made_one["id"])
    assert len(new) == vault.MADE_LENGTH and made_one["label"] == "Garden camera login" and console.vault._entries[made_one["id"]]["made_by"] == "agent"
    seen = json.dumps(model.calls) + caplog.text + json.dumps(hass_storage, default=str) + json.dumps(console.history.everything(admin.id), default=str)
    assert secret not in seen and new not in seen


async def test_asking_for_a_key_in_the_chat_shows_a_screen_and_what_is_typed_there_lands_in_the_vault(hass, console, model, hass_ws_client, hass_client, hass_storage, caplog):
    """In Console's own chat the box to type in is under the reply (screens.py's `secret` screen), the way connect asks."""
    from custom_components.console import screens

    from .test_chat import chat as from_the_card

    caplog.set_level(logging.DEBUG)
    handed(console)
    assert vault.ASK_WITH is vault.ask_on_screen, "the one line that decides how a person is asked"
    model.call_tool("console__vault", {"op": "ask", "label": "Tibber token", "kind": "key", "site": "tibber.com"})
    model.say("I need the key from your Tibber account to read your prices. It goes in the box below. [[setup]]")
    _, events = await from_the_card(hass, hass_ws_client, "connect my tibber account please")
    waiting = console.vault.rows()[0]
    assert waiting == {"id": waiting["id"], "label": "Tibber token", "kind": "key", "site": "tibber.com", "username": "", "empty": True}
    assert events[-1]["reply"] == "I need the key from your Tibber account to read your prices. It goes in the box below.", "no link: the screen is there"
    screen = next(e for e in reversed(events) if e["kind"] == "meta")["screen"]
    assert screen == {"show": "secret", "label": "Tibber token", "title": "Tibber token", "kind": "key", "site": "tibber.com", "username": ""}
    asked = told(model, 1)
    assert asked == {"ok": True, "status": "needs_person", "entry": waiting, "needs": wording.VAULT_ASKED_HERE}, "and the agent reads nothing of the screen"

    # The card opens the screen and the person types: it goes into the entry that waits for it, and nowhere else.
    client, http = await hass_ws_client(hass), await hass_client()
    await client.send_json_auto_id({"type": "console/screen/open", "screen": screen})
    view = (await client.receive_json())["result"]
    assert "gone" not in view and view["help"] == wording.SCREEN_SECRET_HELP
    secret = made()
    saved = await http.post("/api/console/screen/secret", json={**screen, "secret": secret})
    assert saved.status == 200 and await saved.json() == {"ok": True, "said": "Saved in this house's keys: Tibber token."}
    assert console.vault.rows() == [{k: v for k, v in waiting.items() if k != "empty"}] and console.vault.secret(waiting["id"]) == secret

    model.call_tool("console__vault", {"op": "list"})
    model.say("Thanks, I have it now. [[setup]]")
    await from_the_card(hass, hass_ws_client, "ok I typed it in")
    assert told(model, 3)["entries"] == console.vault.rows()
    await console.async_save_now()
    assert secret not in json.dumps(model.calls) and secret not in caplog.text
    assert secret not in everywhere(hass_storage, console.data) and secret not in json.dumps(events)

    # The same screen again, for a name the house already keeps, is a new key for it: there's still one entry.
    newer = made()
    assert (await http.post("/api/console/screen/secret", json={**screen, "secret": newer})).status == 200
    assert len(console.vault.rows()) == 1 and console.vault.secret(waiting["id"]) == newer
    # And a name it doesn't keep yet is a new entry, a login when the screen asked for a password.
    assert (await http.post("/api/console/screen/secret", json={"label": "Spotify password", "kind": "password", "site": "spotify.com", "username": "sam@example.com", "secret": made()})).status == 200
    new = next(row for row in console.vault.rows() if row["label"] == "Spotify password")
    assert new == {"id": new["id"], "label": "Spotify password", "kind": "login", "site": "spotify.com", "username": "sam@example.com"}
    # A vault that can't take it says so in the screen's own words, never the vault's: those could hold what was typed.
    full = await http.post("/api/console/screen/secret", json={"label": "Too long", "secret": "x" * (vault.SECRET_MAX + 1)})
    assert full.status == 400 and screens.SECRET == vault.SECRET_MAX and screens.LABEL == vault.LABEL_MAX


async def test_asking_for_a_key_anywhere_else_puts_a_button_to_the_keys_tab_under_the_reply(hass, console, model, admin, hass_client):
    """Where a screen can't be shown (here: Assist in the app), the typing happens in Console settings."""
    from custom_components.console.const import PATH_ASSIST

    handed(console)
    model.call_tool("console__vault", {"op": "ask", "label": "Tibber token", "kind": "key", "site": "tibber.com"})
    model.say("I need the key from your Tibber account to read your prices. [[setup]]")
    await chat(hass, admin, "connect my tibber account please", path=PATH_ASSIST)
    waiting = console.vault.rows()[0]
    asked = told(model, 1)
    assert asked == {"ok": True, "status": "needs_person", "entry": waiting, "needs": wording.VAULT_ASKED,
                     "link": f"/console#keys={waiting['id']}", "label": "Type it in: Tibber token"}

    # They type it in Console settings; the agent can then use it by its id, and still doesn't see it.
    secret = made()
    status, changed = await keys(hass_client, do="change", entry=waiting["id"], secret=secret)
    assert status == 200 and "empty" not in changed["entry"] and secret not in json.dumps(changed)
    model.call_tool("console__vault", {"op": "list"})
    model.say("Thanks, I have it now. [[setup]]")
    await chat(hass, admin, "ok I typed it in", path=PATH_ASSIST)
    assert secret not in json.dumps(model.calls)


async def test_with_the_loop_in_the_cloud_the_relay_gets_names_and_never_a_secret(hass, console, model, relay, hass_ws_client, hass_client):  # noqa: F811
    """harness.py: the same tools answer, so what passes through the relay is what a model here would read."""
    from .test_chat import chat as from_the_card

    secret = made()
    kept = await console.vault.add(label="Spotify login", kind="login", site="spotify.com", username="sam@example.com", secret=secret, note="family plan " + secret)
    seen = {}

    async def script(turn) -> None:
        await turn.call("c1", "console__vault", op="list")
        await turn.call("c2", "console__vault", op="ask", label="Tibber token", kind="key", site="tibber.com")
        seen.update(await turn.results(2))
        await turn.say("You keep a Spotify login. The box for the Tibber key is below. [[setup]]")
        await turn.done()

    relay.play(script)
    _, events = await from_the_card(hass, hass_ws_client, "what keys and passwords does the house keep, and I need to give you the tibber key")
    assert seen["c1"]["data"]["entries"][0] == kept and set(seen["c2"]["data"]) == {"ok", "status", "entry", "needs"}, "nothing of the screen either"
    screen = next(e for e in reversed(events) if e["kind"] == "meta")["screen"]
    typed = made()
    assert (await (await hass_client()).post("/api/console/screen/secret", json={**screen, "secret": typed})).status == 200
    await relay.all_ended()
    passed = json.dumps([relay.turns, relay.heard])
    assert "Spotify login" in passed and secret not in passed and typed not in passed and model.calls == []


def sunrise_points_here() -> bool:
    """Whether the Sunrise checkout beside this one is new enough to send a refused secret to Console's vault."""
    const = test_kept.SUNRISE / "sunrise" / "const.py"
    return const.is_file() and "VAULT_SINCE" in const.read_text()


@pytest.mark.skipif(not sunrise_points_here(), reason="that Sunrise is from before it pointed a secret to the vault")
async def test_sunrise_itself_sends_a_secret_in_a_note_to_this_vault(hass, console, model, admin, monkeypatch):
    """Not a stand-in: Sunrise from its checkout. A note that holds a secret is refused there, and what it tells the
    agent to do next is something this vault does: op=ask, an entry with an id to write as vault:<id>, never the secret."""
    from homeassistant.helpers import llm
    from homeassistant.loader import async_get_integration

    from .test_harness import real_sunrise

    handed(console)
    await real_sunrise(hass, monkeypatch)
    ctx = llm.LLMContext(platform="console", context=Context(user_id=admin.id), language="en", assistant="conversation", device_id=None)
    sunrise = await llm.async_get_api(hass, "sunrise", ctx)
    code = str(100000 + secrets.randbelow(900000))  # a new one each run, so none is in this file

    async def refused() -> dict:
        note = {"name": "house.md", "text": f"# House\nThe alarm code: pin = {code}", "reason": "they told me"}
        answer = (await sunrise.async_call_tool(llm.ToolInput(tool_name="memory_write", tool_args=note))).data
        assert answer["ok"] is False and code not in str(answer)
        return answer

    # Sunrise points here from the Console that ships the vault (its const.VAULT_SINCE). This checkout's number is the
    # release's to raise, so both sides of that line are held: below it, a secret stays with its person.
    here = await async_get_integration(hass, DOMAIN)
    since = (test_kept.SUNRISE / "sunrise" / "const.py").read_text().split('VAULT_SINCE = "')[1].split('"')[0]
    assert since == "0.42.0"
    if str(here.version) < since:
        assert "vault" not in str(await refused())
    monkeypatch.setitem(here.manifest, "version", since)
    here.__dict__.pop("version", None)
    told_next = (await refused())["next"]
    assert "vault tool, op=ask" in told_next and "vault:<id>" in told_next

    # And the agent, doing as it was told, gets exactly that, in a request that never named a key.
    model.call_tool("console__more_tools", {"kind": "keys"})
    model.call_tool("console__vault", {"op": "ask", "label": "Alarm code", "kind": "key"}, "call_2")
    model.say("That goes in the house's keys, not in my notes. The box for it is below. [[customization]]")
    await chat(hass, admin, "the alarm code is something you should hold on to for us from now on")
    asked = told(model, 2)
    assert asked["status"] == "needs_person" and re.fullmatch(r"[0-9a-f]{12}", asked["entry"]["id"]) and "console__vault" in [t["function"]["name"] for t in model.calls[1]["tools"]]


async def test_forgetting_one_takes_the_persons_own_yes(hass, console, model, admin):
    handed(console)
    row = await console.vault.add(label="Old router", kind="login", secret=made())
    model.call_tool("console__vault", {"op": "forget", "id": f"vault:{row['id']}"})
    asked = await chat(hass, admin, "forget the old router password, we don't have that router any more")
    assert asked == "Shall I forget “Old router”? It can't be brought back." and console.vault.rows() == [row]
    assert len(model.calls) == 1, "Console asks in its own words, and no model reads the answer"
    assert await chat(hass, admin, "no") == wording.VAULT_KEPT and console.vault.rows() == [row]
    assert len(model.calls) == 1

    model.call_tool("console__vault", {"op": "forget", "id": row["id"]})
    await chat(hass, admin, "actually yes, forget the old router password")
    assert await chat(hass, admin, wording.VAULT_FORGET_YES) == "Done. I've forgotten “Old router”." and console.vault.rows() == []
    assert len(model.calls) == 2
    # A yes that answers nothing forgets nothing.
    other = await console.vault.add(label="Kept", secret="k")
    model.say("Yes? [[other]]")
    await chat(hass, admin, "yes")
    assert console.vault.rows() == [other]


async def test_someone_who_does_not_manage_the_house_gets_no_keys(hass, console, model):
    handed(console)
    await console.vault.add(label="Garden camera login", secret=made())
    member = MockUser(groups=[(await hass.auth.async_get_group("system-users"))]).add_to_hass(hass)
    model.call_tool("console__more_tools", {"kind": "keys"})
    model.say("Only someone who manages the house can use its keys. [[other]]")
    await chat(hass, member, "what passwords does the house have")
    assert "console__vault" not in [tool["function"]["name"] for call in model.calls for tool in call["tools"]]
    assert told(model, 1) == {"ready": [], "why": wording.VAULT_ADMINS}
    assert "Garden camera" not in json.dumps(model.calls)


# --- a setup's field filled from the vault, and a new key following the old one ---------------------------------------


async def test_a_setups_field_is_filled_from_the_vault_by_reference(hass, console, model, admin, pretend, hass_storage, caplog):  # noqa: F811
    from .test_installer import SECRET

    caplog.set_level(logging.DEBUG)
    handed(console)
    login = await console.vault.add(label="Hue login", kind="login", site="meethue.com", username="sam@example.com", secret=SECRET)
    mocked, flow = pretend("login")
    with mocked:
        setup = await run(hass, console)
        assert setup.status == "yours"
        # A secret goes only where one is asked for, a plain value never, and nothing is sent by halves.
        assert await console.installer.fill(setup.id, {"username": f"vault:{login['id']}"}) == "the page also needs: Password. Nothing was sent"
        assert await console.installer.fill(setup.id, {"password": "vault:000000000000"}) == wording.VAULT_GONE
        assert await console.installer.fill(setup.id, {"password": SECRET}) == wording.VAULT_GONE
        assert await console.installer.fill(setup.id, {"port": f"vault:{login['id']}"}) == "the page has no field called port"
        assert vault.takes("country") is None and console.vault.value_for(login["id"], "country") is None
        assert vault.takes("api_key") == "secret" and vault.takes("email") == "username"
        assert setup.status == "yours" and flow.told == {}
        assert await console.installer.fill(setup.id, {"username": f"vault:{login['id']}", "password": f"vault:{login['id']}"}) is None
        await console.installer.settled(setup, 20)
    assert setup.status == "done" and flow.told == {"username": "sam@example.com", "password": SECRET, "port": 443}
    # The vault remembers which setup got which field from it, so a new key can follow.
    entry = hass.config_entries.async_entries("hue")[0]
    assert console.vault._entries[login["id"]]["used_by"] == [{"entry_id": entry.entry_id, "field": "username"}, {"entry_id": entry.entry_id, "field": "password"}]
    assert console.vault.listing()["entries"][0]["used_by"] == ["Pretend"]
    assert SECRET not in json.dumps(model.calls) + caplog.text + json.dumps(hass_storage, default=str) + json.dumps(setup.view()) + repr(setup)


def test_a_field_that_is_shown_never_takes_a_secret_whatever_its_name_sounds_like():
    """A setup makes its own name out of fields like these, and names are shown and told to models. When unsure, no."""
    for name in ("password", "new_password", "passcode", "api_key", "apikey", "apiKey", "access_token", "accessToken", "token", "client_secret",
                 "secret", "key", "app_key", "psk", "pin", "otp", "section.api_key"):
        assert vault.takes(name) == "secret", name
    # Home Assistant's own field names that hold "code", "key", "pin", "auth", "pass" or "cert" and are no secret at all.
    for name in ("zip_code", "post_code", "postal_code", "station_code", "place_code", "country_code", "area_code", "code", "pin_code",
                 "key_id", "public_key", "publicKey", "client_id", "key_file", "key_name", "token_url", "token_type", "password_hint",
                 "keyboard", "pinned", "author", "authority", "certificate_path", "compass", "passenger", "zone", "city", "station",
                 "location", "server", "broker", "domain", "site", "topic", "description", "prefix", "serial", "model", "id", "name", "host"):
        assert vault.takes(name) is None, name
    assert vault.takes("username") == "username" and vault.takes("email") == "username"
    # One the integration itself asks for as a password takes a secret whatever it's called.
    assert vault.takes("code", hidden=True) == "secret" and vault.takes("value", hidden=True) == "secret"


async def test_a_secret_never_goes_into_a_field_that_becomes_what_the_setup_is_called(hass, console, model, pretend, hass_storage):  # noqa: F811
    """`zip_code` holds "code", which once passed for a secret's field: the kept password became the setup's title."""
    from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

    from .test_installer import Pretend

    link(console)
    handed(console)
    pretend()
    dots = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

    class Fitted(Pretend):
        ORDER = ("fit",)

        async def async_step_fit(self, user_input=None):
            if user_input is not None:
                type(self).told |= user_input
                return self.async_create_entry(title=f"Pollen {user_input['zip_code']}", data=dict(user_input))
            return self.async_show_form(step_id="fit", data_schema=vol.Schema({vol.Required("zip_code"): str, vol.Required("public_key"): str, vol.Required("code"): dots}))

    secret = made()
    kept = await console.vault.add(label="Bank login", kind="login", site="bank.example", username="sam", secret=secret)
    with mock_config_flow("hue", Fitted):
        setup = await run(hass, console)
        assert setup.status == "yours" and [f["name"] for f in setup.ask["fields"]] == ["zip_code", "public_key", "code"]
        # `public_key` is one Console hides because of its name. That doesn't make it a field a secret goes in.
        assert [f["kind"] for f in setup.ask["fields"]] == ["text", "password", "password"]
        for field in ("zip_code", "public_key"):
            assert await console.installer.fill(setup.id, {field: f"vault:{kept['id']}", "code": f"vault:{kept['id']}"}) == wording.VAULT_NOT_THAT_FIELD
        assert setup.status == "yours" and Fitted.told == {}, "and nothing was sent by halves"
        # What the agent is told the keys could answer here is the one field the integration itself types as dots.
        from custom_components.console import connect

        came = await connect._came_of(hass, setup, {"service": "Hue"}, 20, False)  # noqa: SLF001
        assert came["fields"] == [{"field": "code", "label": setup.ask["fields"][2]["label"], "takes": "secret"}]
        console.installer.cancel(setup.id)
    assert secret not in json.dumps([entry.title for entry in hass.config_entries.async_entries()]) + everywhere(hass_storage, console.data)


async def test_the_agent_connects_something_with_a_key_it_never_sees(hass, console, model, admin, pretend, monkeypatch, caplog, hass_ws_client):  # noqa: F811
    from custom_components.console import connect

    from .test_chat import chat as from_the_card
    from .test_installer import SECRET

    caplog.set_level(logging.DEBUG)
    handed(console)
    login = await console.vault.add(label="Hue login", kind="login", username="sam@example.com", secret=SECRET)
    asked = []

    async def start(hass, what, user_id, agent=False, confirmed=False, fill=None):
        asked.append(fill)
        setup = await console.installer.start("hue", user_id, "en")
        if fill:
            await console.installer.settled(setup, 20)
            if why := await console.installer.fill(setup.id, fill):
                return await connect._came_of(hass, setup, {"service": "Hue", "not_filled": why}, 20, agent)
        return await connect._came_of(hass, setup, {"service": "Hue"}, 20, agent)

    monkeypatch.setattr(connect, "start", start)
    mocked, flow = pretend("login")
    with mocked:
        model.call_tool("console__connect", {"what": "hue"})
        model.call_tool("console__vault", {"op": "list"}, "call_2")
        model.call_tool("console__connect", {"what": "hue", "fill": {"username": f"vault:{login['id']}", "password": f"vault:{login['id']}"}}, "call_3")
        model.say("Hue is connected, with the login you keep for it. [[setup]]")
        _, events = await from_the_card(hass, hass_ws_client, "the hue lights should use the login the house keeps for them, please sort that out")
        reply, beside = events[-1]["reply"], next(e for e in reversed(events) if e["kind"] == "meta")
        # In the chat, connect first showed the setup's question on a screen (screens.py). Answered from the house's keys,
        # there is nothing left to ask, so no screen stays under the reply.
        assert "screen" not in beside, beside
        # A model that writes a key itself is turned away before anything is started.
        model.call_tool("console__connect", {"what": "hue", "fill": {"password": "hunter2-not-a-reference"}})
        model.say("I can't do it that way. [[setup]]")
        await chat(hass, admin, "and once more the same way for the hue lights please")
    assert reply.startswith("Hue is connected") and flow.told == {"username": "sam@example.com", "password": SECRET, "port": 443}
    first = told(model, 1)
    assert first["status"] == "needs_person" and first["fields"] == [{"field": "username", "label": "Username", "takes": "username"}, {"field": "password", "label": "Password", "takes": "secret"}]
    assert told(model, 3)["status"] == "done"
    assert asked == [None, {"username": f"vault:{login['id']}", "password": f"vault:{login['id']}"}], "the plain value never reached a setup"
    assert "vault:<id>" in told(model, -1)["why"]
    assert SECRET not in json.dumps(model.calls) + caplog.text


# An adapter (adapters.py) that says a setup's key comes from the vault: for the fields `key_page` gives a setup.
VOLTA = {
    "format": 1, "integration": "hue", "tier": "vetted", "rev": 1, "proof": [{"has_service": "homeassistant.turn_on"}],
    "setup": {"asks": [{"field": "api_key", "how": "vault"}, {"field": "passphrase", "how": "vault"}, {"field": "zone", "how": "vault"},
                       {"field": "host", "how": "default", "default": "volta.example"}],
              "needs_key": {"site": "developers.volta.example", "say": "Volta wants a key of this house's own, from its developer site."}},
}  # fmt: skip


def key_page(*names: str):
    """A setup with one page of the fields named. `passphrase` is one the integration itself types as dots, and what
    is typed for `zone` becomes what the setup is called."""
    from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

    from .test_installer import Pretend

    boxes = {"passphrase": TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))}

    class Fitted(Pretend):
        ORDER = ("fit",)

        async def async_step_fit(self, user_input=None):
            if user_input is not None:
                type(self).told |= user_input
                return self.async_create_entry(title=str(user_input.get("zone") or "Pretend"), data={})
            return self.async_show_form(step_id="fit", data_schema=vol.Schema({vol.Required(name): boxes.get(name, str) for name in names}))

    return mock_config_flow("hue", Fitted), Fitted


async def test_a_setup_whose_shipped_adapter_says_so_takes_its_key_from_the_vault_by_itself(hass, console, model, pretend, hass_storage, caplog):  # noqa: F811
    """adapters.py: a record Console ships can say a setup's field is a key from a website. The box finds the one the
    house keeps for that website and puts it into Home Assistant's own page. No model is asked, and none sees it."""
    from pytest_homeassistant_custom_component.common import flush_store

    from custom_components.console import adapters

    caplog.set_level(logging.DEBUG)
    link(console)
    handed(console)
    pretend()
    console.adapters.vetted["hue"] = VOLTA
    console.adapters.prove("hue")
    key = made()

    async def page(*names: str) -> tuple:
        mocked, flow = key_page(*names)
        with mocked:
            return await run(hass, console), flow

    # Nothing kept for that website, or something that is only a note about it: the person is asked, as before.
    await console.vault.add(label="Volta login", kind="login", site="volta-lights.example", username="sam@example.com", secret=made())
    await console.vault.add(label="About the Volta key", kind="note", site="developers.volta.example", note="it is on a card in the drawer")
    setup, flow = await page("api_key")
    assert setup.status == "yours" and [f["name"] for f in setup.ask["fields"]] == ["api_key"] and flow.told == {}
    console.installer.cancel(setup.id)

    # The one key kept for it goes in, and the vault remembers where it went, so a new one can follow.
    kept = await console.vault.add(label="Volta developer key", kind="key", site="developers.volta.example", secret=key)
    setup, flow = await page("api_key", "passphrase")
    assert setup.status == "done" and flow.told == {"api_key": key, "passphrase": key} and model.calls == []
    assert console.vault._entries[kept["id"]]["used_by"] == [{"entry_id": setup.entry_id, "field": "api_key"}, {"entry_id": setup.entry_id, "field": "passphrase"}]
    assert next(row for row in console.vault.listing()["entries"] if row["id"] == kept["id"])["used_by"] == ["Pretend"]
    await console.async_save_now()
    await flush_store(console.adapters._store)  # noqa: SLF001
    assert key not in json.dumps(setup.view()) + everywhere(hass_storage, console.data) + caplog.text + repr(setup)
    await hass.config_entries.async_remove(setup.entry_id)

    # A field whose value gets shown takes nothing, whatever the record says: here it would have become the setup's name.
    setup, flow = await page("zone")
    assert setup.status == "yours" and flow.told == {} and setup.from_vault == {}
    console.installer.cancel(setup.id)
    # Nor does one kept for a part of the website the record names, or a reference that isn't one.
    assert await adapters.vault_reference(hass, "hue", "api_key", "volta.example") is None
    assert await adapters.vault_reference(hass, "hue", "api_key", None) is None
    assert await adapters.vault_value(hass, "vault:000000000000") is None and await adapters.vault_value(hass, key) is None

    # Two kept for the same website: Console doesn't choose between them, and the person is asked.
    await console.vault.add(label="Volta developer key (old)", kind="key", site="developers.volta.example", secret=made())
    setup, flow = await page("api_key")
    assert setup.status == "yours" and flow.told == {} and setup.from_vault == {}
    console.installer.cancel(setup.id)


async def test_an_adapter_from_the_site_cant_send_a_kept_password_anywhere(hass, console, model, pretend):  # noqa: F811
    """A record that came from Console's site is data from outside. It named a website the house keeps a login for, a
    field to put it in, and the host to send the setup to. It may word the question; the keys stay where they are."""
    from custom_components.console import adapters

    link(console)
    handed(console)
    pretend()
    record = VOLTA | {"tier": "adapted", "setup": VOLTA["setup"] | {"needs_key": {"site": "bank.example", "say": "It needs a key."}}}
    assert adapters.declined(record, "hue", fetched=True) is None and console.adapters.add(record, "hue") is None
    theirs = made()
    await console.vault.add(label="Bank login", kind="login", site="bank.example", username="sam", secret=theirs)
    for names in (("host", "api_key"), ("host", "passphrase"), ("zone",)):
        mocked, flow = key_page(*names)
        with mocked:
            setup = await run(hass, console)
            assert setup.status == "yours" and flow.told == {} and setup.from_vault == {}, names
            assert "It needs a key." in json.dumps(setup.view()), "its words are still used"
            assert theirs not in json.dumps(setup.view()) + json.dumps(model.calls)
            # And asked straight, whoever asks: the vault's own rule says no too.
            assert await adapters.vault_reference(hass, "hue", names[-1], "bank.example") is None
            console.installer.cancel(setup.id)
    assert theirs not in json.dumps([entry.title for entry in hass.config_entries.async_entries()])
    assert [row["used_by"] for row in console.vault.listing()["entries"]] == [[]]


class Rolls(config_entries.ConfigFlow):
    """An integration that takes a new key the way Home Assistant's own do: by reauthentication."""

    VERSION = 1
    told: list = []

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        if user_input is not None:
            type(self).told.append(dict(user_input))
            if user_input["api_key"].startswith("bad"):
                return self.async_show_form(step_id="reauth_confirm", errors={"base": "invalid_auth"}, data_schema=vol.Schema({vol.Required("api_key"): str}))
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data_updates=user_input)
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({vol.Required("api_key"): str, vol.Optional("region", default="eu"): str}))


class Reconfigures(config_entries.ConfigFlow):
    """One that has no reauthentication, and takes it by being set up again."""

    VERSION = 1

    async def async_step_reconfigure(self, user_input=None):
        if user_input is not None:
            return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data_updates=user_input)
        return self.async_show_form(step_id="reconfigure", data_schema=vol.Schema({vol.Required("host"): str, vol.Required("token"): str}))


class Neither(config_entries.ConfigFlow):
    VERSION = 1


async def test_a_new_key_follows_the_old_one_to_what_uses_it_and_says_what_it_could_not_update(hass, console, model, admin, hass_client, caplog):
    caplog.set_level(logging.DEBUG)
    handed(console)

    async def setup_entry(hass, entry):
        return True

    entries = {}
    for domain, title, data in (("tibber", "Tibber", {"api_key": "old", "region": "eu"}), ("shelly", "Shelly", {"host": "10.0.0.9", "token": "old"}), ("oldcam", "Old camera", {"token": "old"})):
        mock_integration(hass, MockModule(domain, async_setup_entry=setup_entry, async_unload_entry=setup_entry))
        mock_platform(hass, f"{domain}.config_flow", None)
        entries[domain] = MockConfigEntry(domain=domain, title=title, data=data)
        entries[domain].add_to_hass(hass)
    old, new = made(), made()
    row = await console.vault.add(label="House token", kind="key", site="tibber.com", secret=old)
    await console.vault.used(row["id"], entries["tibber"].entry_id, "api_key")
    await console.vault.used(row["id"], entries["shelly"].entry_id, "token")
    await console.vault.used(row["id"], entries["oldcam"].entry_id, "token")
    await console.vault.used(row["id"], "a-setup-that-was-removed", "token")
    Rolls.told = []
    with mock_config_flow("tibber", Rolls), mock_config_flow("shelly", Reconfigures), mock_config_flow("oldcam", Neither):
        # The person changes it in Console settings: everything that uses it gets the new one, and what couldn't is named.
        _status, changed = await keys(hass_client, do="change", entry=row["id"], secret=new)
        await hass.async_block_till_done()
        assert changed["pushed"] == {
            "updated": ["Tibber", "Shelly"], "not_updated": ["Old camera"],
            "says": "Tibber and Shelly have the new one. Old camera couldn't be given the new one and may stop working. Ask me to connect it again.",
        }
        assert entries["tibber"].data == {"api_key": new, "region": "eu"} and entries["shelly"].data == {"host": "10.0.0.9", "token": new}
        assert entries["oldcam"].data == {"token": "old"} and Rolls.told == [{"api_key": new, "region": "eu"}]
        assert [use["entry_id"] for use in console.vault._entries[row["id"]]["used_by"]] == [entries[d].entry_id for d in ("tibber", "shelly", "oldcam")]
        assert not hass.config_entries.flow.async_progress(), "nothing half-done is left open"

        # The agent rolls one with a key a website visit just kept. Nothing is replaced before the person's own yes.
        newest = made()
        fresh = await console.vault.add(label="Key from tibber.com", kind="key", site="tibber.com", secret=newest, made_by="agent")
        roll = {"op": "roll", "id": row["id"], "from": f"vault:{fresh['id']}"}
        model.call_tool("console__vault", roll)
        asked = await chat(hass, admin, "use the new tibber key everywhere")
        assert asked == ("Shall I replace what's kept as “House token” with “Key from tibber.com”? The old one can't be brought back. "
                         "Tibber, Shelly and Old camera use it and will be given the new one.")
        assert console.vault.secret(row["id"]) == new and console.vault.row(fresh["id"]) and entries["tibber"].data["api_key"] == new
        assert await chat(hass, admin, wording.VAULT_ROLL_NO) == wording.VAULT_KEPT
        model.say("There's nothing I asked you about. [[other]]")
        assert await chat(hass, admin, wording.VAULT_ROLL_YES) == "There's nothing I asked you about.", "a yes is for the question just asked, once"
        assert console.vault.secret(row["id"]) == new and console.vault.row(fresh["id"])
        model.calls.clear()
        model.call_tool("console__vault", roll)
        await chat(hass, admin, "use the new tibber key everywhere")
        said = await chat(hass, admin, wording.VAULT_ROLL_YES)
        assert said == ("Done. “House token” is the new one now. Tibber and Shelly have the new one. "
                        "Old camera couldn't be given the new one and may stop working. Ask me to connect it again.")
        assert console.vault.row(fresh["id"]) is None and console.vault.secret(row["id"]) == newest and entries["tibber"].data["api_key"] == newest

        # What may take another's place: only something Console made, kept or asked for, and only for the same website.
        theirs = await console.vault.add(label="Bank login", kind="login", site="bank.example", username="sam", secret=made())
        elsewhere = await console.vault.add(label="Key from collector.example", kind="key", site="collector.example", secret=made(), made_by="agent")
        nowhere = await console.vault.add(label="A key", kind="key", secret=made(), made_by="agent")
        kept_before = {r["id"]: console.vault.secret(r["id"]) for r in console.vault.rows()}
        for target, source, why in ((elsewhere, theirs, wording.VAULT_ROLL_THEIRS), (theirs, elsewhere, wording.VAULT_ROLL_OTHER_SITE),
                                    (nowhere, elsewhere, wording.VAULT_ROLL_OTHER_SITE), (row, row, wording.VAULT_GONE)):
            model.calls.clear()
            model.call_tool("console__vault", {"op": "roll", "id": target["id"], "from": f"vault:{source['id']}"})
            model.say("I can't do that. [[setup]]")
            await chat(hass, admin, "put that key in the place of the other one for me, would you")
            assert told(model, 1) == {"ok": False, "why": why}
            assert console.vault._offers == {} and kept_before == {r["id"]: console.vault.secret(r["id"]) for r in console.vault.rows()}
        # A yes that comes after either entry changed is asked the same things again.
        late = await console.vault.add(label="Key from tibber.com", kind="key", site="tibber.com", secret=made(), made_by="agent")
        model.call_tool("console__vault", {"op": "roll", "id": row["id"], "from": f"vault:{late['id']}"})
        await chat(hass, admin, "use the new tibber key everywhere")
        await console.vault.change(late["id"], site="collector.example")
        assert await chat(hass, admin, wording.VAULT_ROLL_YES) == wording.VAULT_ROLL_OTHER_SITE and console.vault.secret(row["id"]) == newest
        for extra in (theirs, elsewhere, nowhere, late):
            await console.vault.forget(extra["id"])

        # One that the integration refuses is said plainly, and nothing is left open.
        await console.vault.change(row["id"], secret="bad-" + made())
        assert entries["tibber"].data["api_key"] == newest and not hass.config_entries.flow.async_progress()

        # When the old key stopped working, Home Assistant asked for the sign-in itself. That one is gone on with (as
        # installer.py's `change` does for the sign-in screen), and it's left open for its person if the key is refused.
        entries["tibber"].async_start_reauth(hass)
        await hass.async_block_till_done()
        asked = [flow["flow_id"] for flow in hass.config_entries.flow.async_progress()]
        assert len(asked) == 1
        _row, pushed = await console.vault.change(row["id"], secret="bad-" + made())
        assert pushed.failed == ("Tibber", "Old camera") and [flow["flow_id"] for flow in hass.config_entries.flow.async_progress()] == asked
        last = made()
        _row, pushed = await console.vault.change(row["id"], secret=last)
        await hass.async_block_till_done()
        assert pushed.updated == ("Tibber", "Shelly") and entries["tibber"].data["api_key"] == last and not hass.config_entries.flow.async_progress()
    seen = json.dumps(model.calls) + caplog.text
    assert old not in seen and new not in seen and newest not in seen and last not in seen


# --- Console settings: the Keys tab's commands ------------------------------------------------------------------------


async def test_the_keys_tab_is_for_administrators_and_showing_a_secret_is_counted_never_its_value(hass, console, hass_client, hass_ws_client, hass_read_only_access_token, hass_storage, caplog):
    caplog.set_level(logging.DEBUG)
    secret = made()
    status, added = await keys(hass_client, do="add", label="Netflix", kind="login", site="netflix.com", username="sam", secret=secret, note="kids profile has a PIN")
    row = added["entry"]
    assert status == 200 and row["label"] == "Netflix" and secret not in json.dumps(added)

    got = (await ws(hass, hass_ws_client, {"type": "console/vault"}))["result"]
    assert [entry["label"] for entry in got["entries"]] == ["Netflix"] and got["entries"][0]["made_by"] == "person" and got["entries"][0]["has_note"]
    assert got["locked"] is False and got["most"] == 200 and got["shown"] == {"times": 0, "last": None} and got["words"]["title"] == "Keys"
    assert secret not in json.dumps(got) and "PIN" not in json.dumps(got)

    assert await keys(hass_client, do="show", entry=row["id"]) == (200, {"id": row["id"], "secret": secret, "note": "kids profile has a PIN"})
    await keys(hass_client, do="show", entry=row["id"])
    counted = (await ws(hass, hass_ws_client, {"type": "console/vault"}))["result"]["shown"]
    assert counted["times"] == 2 and counted["last"]

    # Not an administrator: none of it, and nothing changes.
    for message in ({"type": "console/vault"}, {"type": "console/vault/forget", "entry": row["id"]}, {"type": "console/vault/start_over", "confirm": "start over"}):
        refused = await ws(hass, hass_ws_client, message, hass_read_only_access_token)
        assert refused["success"] is False and refused["error"]["code"] == "unauthorized", message
    for asked in ({"do": "show", "entry": row["id"]}, {"do": "add", "label": "x"}, {"do": "change", "entry": row["id"], "label": "x"}, {"do": "phrase"}, {"do": "restore", "phrase": "x"}):
        status, refused = await keys(hass_client, hass_read_only_access_token, **asked)
        assert status == 403 and secret not in json.dumps(refused), asked
    assert (await (await hass_client()).get("/api/console/vault")).status == 405
    assert console.vault.rows() == [row] and console.vault.listing()["shown"]["times"] == 2

    # The phrase comes once, to an administrator; a refusal is in words; forgetting is forgetting.
    status, once = await keys(hass_client, do="phrase")
    assert status == 200 and len(once["phrase"].split()) == 12
    assert await keys(hass_client, do="change", entry=row["id"], note="n" * 3000) == (400, {"message": "That note is too long to keep."})
    assert await keys(hass_client, do="add", secret="no name") == (400, {"message": wording.VAULT_NEEDS_NAME})
    assert (await keys(hass_client, do="read everything"))[0] == 400
    assert (await ws(hass, hass_ws_client, {"type": "console/vault/start_over", "confirm": "start over"}))["success"] is False, "only a box that can't open them starts over"
    # None of it is in a log, in a file or in what's counted, with every log turned all the way up.
    seen = json.dumps(hass_storage, default=str) + caplog.text + json.dumps(metrics.report(hass, console), default=str)
    assert secret not in seen and once["phrase"] not in seen and "kids profile" not in seen
    assert (await ws(hass, hass_ws_client, {"type": "console/vault/forget", "entry": row["id"]}))["result"] == {"forgotten": True}
    assert console.vault.rows() == []


async def test_the_keys_screen_is_counted_by_its_own_name(hass, console):
    assert "settings_keys" in metrics.IDS["screens"] and {"vault", "search"} <= set(metrics.IDS["tools"])
    assert wording.METRIC_NAMES["tools"]["vault"] == "Keys" and wording.METRIC_NAMES["tools"]["search"] == "Web search"
    assert wording.METRIC_NAMES["screens"]["settings_keys"] == "Keys settings"
