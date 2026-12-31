"""Spotify on the house's speakers (music_spotify.py): "connect Spotify" leads straight to signing in to
Spotify, Console answers every page of Music Assistant's setup that isn't a person's, and what is a person's
is asked in plain words, one thing at a time. A page nobody read is never guessed at.

Music Assistant is a stand-in (tests/music_server.py) that walks Spotify's setup as its 2.11.3 source does.
No real Spotify was signed in to, and no real player was paired."""

from __future__ import annotations

import logging
import re

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components import frontend

from custom_components.console import catalog, connect, music_app, music_setup, music_spotify, wording
from custom_components.console.const import DOMAIN

from .conftest import link
from .music_server import KEY, SPOTIFY_PAGE, Server, console, found_on_the_network, home_assistants_setup, looked, owner, until
from .test_chat import chat

async def test_tapping_the_boxs_own_music_among_what_was_found_never_asks_for_a_sign_in(hass, aioclient_mock, its_setup):
    """A list that was drawn before Console linked it, or by an older one, still has its tile. Home Assistant's pages for
    it end at Music Assistant's sign-in page, whose button opens 127.0.0.1 on the person's own computer."""
    its_setup.SIGN_IN_PAGE = True
    its_setup.server = server = Server(aioclient_mock, window=False)
    sam = await owner(hass)
    await console(hass)
    flow_id, installer = await found_on_the_network(hass), hass.data[DOMAIN].installer

    early = await installer.start("music_assistant", sam.id, "en", flow_id)
    assert early.status == "stopped" and early.result["why"] == wording.MUSIC_NOT_YET["closed"] and early.ask is None
    server.up = False
    gone = await installer.start("music_assistant", sam.id, "en", flow_id)
    assert gone.status == "stopped" and gone.result["why"] == wording.MUSIC_NO_SETUP and gone.ask is None
    server.up = server.window = True
    setup = await installer.start("music_assistant", sam.id, "en", flow_id)
    assert setup.status == "done" and setup.result["says"] == wording.MUSIC_READY
    late = await installer.start("music_assistant", sam.id, "en", flow_id)  # linked while the list was on screen
    assert late.status == "done" and len(hass.config_entries.async_entries("music_assistant")) == 1


async def test_somebody_elses_music_found_on_the_network_is_a_persons_to_sign_in_to(hass, aioclient_mock, its_setup):
    its_setup.SIGN_IN_PAGE = True
    its_setup.server = Server(aioclient_mock, window=False)
    sam = await owner(hass)
    await console(hass)
    flow_id = await found_on_the_network(hass, "a-neighbour", "http://10.0.0.9:8095")
    installer = hass.data[DOMAIN].installer
    setup = await installer.start("music_assistant", sam.id, "en", flow_id)
    await until(asks(setup, "do"))
    await installer.answer(setup.id, {})
    await until(asks(setup, "sign_in"))
    assert setup.ask["kind"] == "sign_in" and setup.ask["link"].startswith("http://10.0.0.9:8095/")


THEIR_OWN = "http://ma.test:8095"


@pytest.fixture
def its_setup(hass):
    with home_assistants_setup(hass) as flow:
        yield flow


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(music_setup, "GAPS_S", ())
    monkeypatch.setattr(music_app, "LINK_GAP_S", 0)
    monkeypatch.setattr(music_spotify, "POLL_S", 0.01)


@pytest.fixture
async def house(hass, aioclient_mock, its_setup):
    """A box whose music Console linked by itself, and the person who manages the house."""
    its_setup.server = server = Server(aioclient_mock)
    sam = await owner(hass)
    assert (await console(hass)).state == music_setup.LINKED
    return server, sam, hass.data[DOMAIN].installer


def asks(setup, kind: str):
    return lambda: setup.status == "yours" and setup.ask["kind"] == kind


def answered(server: Server) -> list[dict]:
    """What Console answered Spotify's setup pages with, in order."""
    return [args["values"] for args in server.commands("config/flows/submit") if args["flow_id"] == "s1"]


async def test_connect_spotify_is_a_sign_in_and_console_does_the_rest(house, hass, caplog):
    caplog.set_level(logging.DEBUG)
    server, sam, installer = house
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    # The first thing a person sees is the one thing only they can do: sign in to Spotify, on Spotify's own page.
    assert setup.ask["link"] == SPOTIFY_PAGE and setup.ask["label"] == "Sign in to Spotify"
    assert answered(server) == []

    server.signed_in()  # they did, and Spotify sent them back to the box
    await until(asks(setup, "do"))
    # Console chose Spotify's own player by itself. Fetching it needs a yes that is nobody else's to give.
    assert answered(server) == [{"playback_backend": "soloist"}] and not server.agreed
    assert setup.ask["label"] == wording.MUSIC_SPOTIFY_PLAYER_YES and setup.ask["links"] == [music_spotify.TERMS]
    await installer.answer(setup.id, {})
    await until(asks(setup, "fields"))
    assert server.agreed

    # The key only their Spotify account can make: asked once, in a field typed as dots, with the page that makes it.
    (field,) = setup.ask["fields"]
    assert field["kind"] == "password" and setup.ask["secret"] and setup.ask["links"] == [music_spotify.KEY_PAGE]
    await installer.answer(setup.id, {"key": f"  {KEY} "})
    await until(asks(setup, "wait"))
    assert server.key == KEY
    assert "Music Assistant Pairing" in setup.ask["text"]  # the name their Spotify app will show

    server.paired()  # they chose it in their Spotify app
    await until(lambda: setup.status == "done")
    assert answered(server)[-1] == {"use_developer_key": False}  # no key of a developer's is wanted
    assert server.sources == ["spotify--1"] and setup.result["says"] == wording.MUSIC_SPOTIFY_DONE
    assert [line["text"] for line in setup.log] == [
        wording.MUSIC_SPOTIFY_OPENING, wording.MUSIC_SPOTIFY_SIGNED_IN, wording.MUSIC_SPOTIFY_PLAYER_SAID, wording.MUSIC_SPOTIFY_PAIRED]
    # The key is in Music Assistant and nowhere else: not in the setup a screen is sent, not in a log.
    written = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("pytest_homeassistant"))
    assert KEY not in written and KEY not in str(setup.view()) and KEY not in str(vars(setup))
    assert music_spotify.driver_of(hass, setup.id) is None  # and its driver, which held it, is gone


async def test_said_in_the_chat_it_goes_to_the_house_music_and_asks_for_no_key(house, hass):
    server, sam, _installer = house
    came = await connect.start(hass, "Spotify", sam.id)
    assert came["ok"] and came["status"] == "needs_person" and came["kind"] == "sign_in"
    assert "needs_key" not in came and came["what_it_gives"] == wording.MUSIC_SPOTIFY_GIVES
    assert came["link"].startswith("/console-home/add?setup=spotify&at=")  # the button under the reply opens the sign-in
    assert connect.says(came) == f"{wording.setup_is_in('Spotify')} {wording.SETUP_NOW['sign_in']}"
    assert server.commands("config/providers/setup")[-1] == {"provider_domain": "spotify"}


async def test_in_the_chat_spotify_is_a_screen_under_the_reply_and_no_model_sees_the_key(house, hass, model, hass_ws_client, hass_client):
    """Asked in Console's own chat, the setup is shown right there (screens.py, www/console-sheet.js): the sign-in
    button, the yes, the key as a field typed as dots, the wait for the Spotify app. Each answer goes over plain HTTP
    into the setup, and none of it to a model."""
    server, _sam, installer = house
    link(hass.data[DOMAIN])
    model.call_tool("console__connect", {"what": "spotify"})
    model.say("It starts with signing in to Spotify: the button is right below. [[setup]]")
    _, events = await chat(hass, hass_ws_client, "could you get my spotify onto the speakers here")
    screen = next(e for e in reversed(events) if e["kind"] == "meta")["screen"]
    assert screen["show"] == "setup" and screen["domain"] == "spotify" and screen["title"] == "Spotify" and screen["id"] in installer.setups
    told = model.calls[-1]["messages"][-1]["content"]
    assert "needs_key" not in told and '"kind":"sign_in"' in told and SPOTIFY_PAGE not in told and "link" not in told

    # The card follows that setup (console/setup/follow) and answers it as the Add tab does.
    follow = await hass_ws_client(hass)
    await follow.send_json_auto_id({"type": "console/setup/follow", "setup_id": screen["id"]})
    assert (await follow.receive_json())["success"]
    seen = (await follow.receive_json())["event"]
    assert seen["ask"]["kind"] == "sign_in" and seen["ask"]["link"] == SPOTIFY_PAGE and seen["ask"]["label"] == "Sign in to Spotify"
    setup, http = installer.setups[screen["id"]], await hass_client()
    server.signed_in()
    await until(asks(setup, "do"))
    assert (await (await http.post(f"/api/console/setup/{setup.id}", json={})).json())["status"] == "working"
    await until(asks(setup, "fields"))
    assert setup.view()["ask"]["secret"] and setup.view()["ask"]["fields"][0]["kind"] == "password"
    await http.post(f"/api/console/setup/{setup.id}", json={"key": KEY})
    await until(asks(setup, "wait"))
    server.paired()
    await until(lambda: setup.status == "done")
    assert server.key == KEY and KEY not in str([call["messages"] for call in model.calls])


async def test_spotify_can_be_taken_out_again(house, hass):
    """The finished setup's "Take it out again" takes the account out of the house's music, and the setup with it."""
    server, sam, installer = house
    server.key = KEY
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    server.signed_in()
    await until(asks(setup, "wait"))
    server.paired()
    await until(lambda: setup.status == "done")
    assert server.sources == ["spotify--1"]
    assert await installer.remove(setup.id) is True
    assert server.sources == [] and setup.id not in installer.setups
    assert server.commands("config/providers/remove") == [{"instance_id": "spotify--1"}]


async def test_a_house_without_its_own_music_keeps_home_assistants_spotify(hass, aioclient_mock, its_setup):
    """Nothing answers at the box's own address: "Spotify" is Home Assistant's own, which wants a key registered."""
    its_setup.server = Server(aioclient_mock, up=False)
    sam = await owner(hass)
    await console(hass)
    came = await connect.start(hass, "Spotify", sam.id)
    assert came["needs_key"] and not came["ok"]
    listing = await catalog.listing(hass)
    assert next(row for row in listing["all"] if row["domain"] == "spotify")["how"] == "key"
    assert listing["gives"]["spotify"] == wording.CONNECT_GIVES["spotify"]


async def test_on_the_music_shelf_spotify_is_a_sign_in(house, hass):
    listing = await catalog.listing(hass)
    assert next(row for row in listing["all"] if row["domain"] == "spotify")["how"] == "online"
    assert listing["gives"]["spotify"] == wording.MUSIC_SPOTIFY_GIVES


async def test_a_key_the_agent_got_is_never_asked_of_the_person(house, monkeypatch):
    """Where the vault and the agent's browser plug in: with a key from there, the person signs in, says yes, and pairs."""
    server, sam, installer = house

    async def from_the_vault(hass, user_id):
        assert user_id == sam.id
        return KEY

    monkeypatch.setattr(music_spotify, "player_key", from_the_vault)
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    server.signed_in()
    await until(asks(setup, "do"))
    await installer.answer(setup.id, {})
    await until(asks(setup, "wait"))
    assert server.key == KEY
    server.paired()
    await until(lambda: setup.status == "done")


async def test_the_one_key_the_house_keeps_for_spotify_is_used_and_two_are_not_guessed_between(house, hass, caplog):
    """The vault is where the key comes from (vault.py): with exactly one kept for Spotify's developer site the
    person is never asked for it; with two, Console doesn't choose, and asks."""
    caplog.set_level(logging.DEBUG)
    server, sam, installer = house
    vault = hass.data[DOMAIN].vault
    assert await music_spotify.player_key(hass, sam.id) is None, "nothing kept: the person is asked"
    await vault.add(label="Spotify login", kind="login", site="spotify.com", username="sam", secret="not-this-one")
    await vault.add(label="A note about Spotify", kind="note", note="the family plan")
    one = await vault.add(label="Spotify player key", kind="key", site=music_spotify.KEY_PAGE, secret=KEY)
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    server.signed_in()
    await until(asks(setup, "do"))
    await installer.answer(setup.id, {})
    await until(asks(setup, "wait"))
    assert server.key == KEY, "it went to Music Assistant, and no page asked the person for it"
    assert KEY not in caplog.text and KEY not in str(setup.view())
    server.paired()
    await until(lambda: setup.status == "done")

    await vault.add(label="Another Spotify key", kind="key", site="developer.spotify.com", secret="another-key-0001")
    assert await music_spotify.player_key(hass, sam.id) is None, "two keys: never a guess between them"
    await vault.forget(one["id"])
    assert await music_spotify.player_key(hass, sam.id) == "another-key-0001"


async def test_a_second_account_needs_only_the_sign_in_and_the_app(house):
    """Music Assistant takes over the key an earlier account brought: no yes and no key are asked again."""
    server, sam, installer = house
    server.key = KEY
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    server.signed_in()
    await until(asks(setup, "wait"))
    server.paired()
    await until(lambda: setup.status == "done")
    assert setup.turn == 2 and answered(server) == [{"playback_backend": "soloist"}, {"use_developer_key": False}]


async def test_a_key_spotify_refuses_is_asked_for_again_in_words(house):
    server, sam, installer = house
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    server.signed_in()
    await until(asks(setup, "do"))
    await installer.answer(setup.id, {})
    await until(asks(setup, "fields"))
    assert not setup.ask["error"]
    await installer.answer(setup.id, {"key": "short"})
    await until(lambda: asks(setup, "fields")() and setup.ask["error"])
    assert setup.ask["error"] == wording.MUSIC_SPOTIFY_KEY_BAD and server.key is None
    await installer.answer(setup.id, {"key": KEY})
    await until(asks(setup, "wait"))


async def test_an_account_without_premium_is_told_so(house):
    server, sam, installer = house
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    server.signed_in(premium=False)
    await until(lambda: setup.status == "stopped")
    assert setup.result["why"] == wording.MUSIC_SPOTIFY_STOPPED["sign_in"]  # it ended while nobody looked: said by where


async def test_where_spotifys_own_player_does_not_run_the_older_one_is_used(house):
    server, sam, installer = house
    server.unsupported = True
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    server.signed_in()
    await until(asks(setup, "wait"))  # no yes, no key: only the Spotify app
    assert answered(server) == [{"playback_backend": "soloist"}, {"playback_backend": "librespot"}, {"playback_auth_method": "spotify_app"}]
    server.paired()
    await until(lambda: setup.status == "done")


async def test_a_page_nobody_read_is_not_guessed_at(house):
    """Music Assistant's setup of Spotify changed: Console stops, and its button opens the page that can finish it."""
    server, sam, installer = house
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    server._page("a_new_page")
    await until(lambda: setup.status == "stopped")
    assert setup.result == {"why": wording.MUSIC_SPOTIFY_BY_HAND, "link": "/console-music", "label": wording.MUSIC_OPEN}
    assert answered(server) == [] and server.spotify is None  # nothing was answered, and nothing is left half done there


async def test_stopping_it_leaves_nothing_half_done(house):
    server, sam, installer = house
    setup = await installer.start("spotify", sam.id, "en")
    await until(asks(setup, "sign_in"))
    installer.cancel(setup.id)
    await until(lambda: server.spotify is None)
    assert server.commands("config/flows/abort") == [{"flow_id": "s1"}] and server.sources == []


async def test_asked_twice_it_is_the_same_setup(house):
    _server, sam, installer = house
    first = await installer.start("spotify", sam.id, "en")
    await until(asks(first, "sign_in"))
    assert await installer.start("spotify", sam.id, "en") is first


async def test_only_someone_who_manages_the_house_connects_it(house, hass):
    server, _sam, installer = house
    guest = await hass.auth.async_create_user("Robin", group_ids=["system-users"])
    setup = await installer.start("spotify", guest.id, "en")
    assert setup.status == "stopped" and setup.result["why"] == wording.SETUP_ADMIN
    assert server.commands("config/providers/setup")[-1] != {"provider_domain": "spotify"}


async def test_music_with_a_password_of_its_own_says_what_comes_first(hass, aioclient_mock):
    """A house that linked Music Assistant by hand and never pressed the one-time button: said, with the page to press it on."""
    Server(aioclient_mock, at=THEIR_OWN, users={"dana": "a password of their own"})
    MockConfigEntry(domain="music_assistant", title="Music Assistant", data={"url": THEIR_OWN}).add_to_hass(hass)
    sam = await owner(hass)
    await console(hass)
    setup = await hass.data[DOMAIN].installer.start("spotify", sam.id, "en")
    await until(lambda: setup.status == "stopped")
    assert setup.result == {"why": wording.MUSIC_SPOTIFY_FIRST, "link": "/console-music", "label": wording.MUSIC_OPEN}


async def test_the_music_page_offers_spotify_until_it_is_connected(house, hass, hass_client):
    server, sam, _installer = house
    page = await hass_client()
    opened = await (await page.post("/api/console/music/session", json={})).json()
    assert opened["ha_login"] and opened["spotify"] is False
    server.sources.append("spotify--1")
    assert (await (await page.post("/api/console/music/session", json={})).json())["spotify"] is True


async def test_tapping_music_assistant_on_a_box_that_came_with_it_asks_nothing(hass, aioclient_mock, its_setup):
    """It wasn't up when Console looked. Tapped on the music shelf, it is linked then: no address, no sign-in."""
    its_setup.server = server = Server(aioclient_mock, up=False)
    sam = await owner(hass)
    await console(hass)
    server.up = True
    installer, linker = hass.data[DOMAIN].installer, music_setup.of(hass)
    setup = await installer.start("music_assistant", sam.id, "en")
    assert setup.status == "done" and setup.result["says"] == wording.MUSIC_READY and not setup.log
    assert hass.config_entries.async_entries("music_assistant") and music_app.PANEL_URL in hass.data[frontend.DATA_PANELS]

    # "Take it out again" is theirs to say, and it holds: Console doesn't quietly link it back.
    assert await installer.remove(setup.id) is True
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries("music_assistant")
    linker.watch()
    assert (await looked(hass)).state == music_setup.OUT and not hass.config_entries.async_entries("music_assistant")
    assert music_app.PANEL_URL not in hass.data[frontend.DATA_PANELS]  # and its page goes with it
    # Tapped again, it is back, as the same account: nothing asked.
    again = await installer.start("music_assistant", sam.id, "en")
    assert again.status == "done" and hass.config_entries.async_entries("music_assistant") and server.asked("/setup") == 1


def test_nothing_a_household_reads_about_music_is_technical():
    """No server, address, port, provider or container, and no settings to go and find (owner, 2026-12-30)."""
    said = [value for name, value in vars(wording).items() if name.startswith("MUSIC_") and isinstance(value, str)]
    said += [*wording.MUSIC_PANEL_WORDS.values(), *wording.MUSIC_NOT_YET.values(), *wording.MUSIC_SPOTIFY_STOPPED.values()]
    said += [wording.CONNECT_GIVES["music_assistant"], wording.CONNECT_GIVES["spotify"]]
    technical = re.compile(r"\b(servers?|address(es)?|ports?|providers?|containers?|tokens?|url|ip|docker|plugins?|integrations?|home assistant|settings >)\b", re.IGNORECASE)
    assert len(said) > 40
    for sentence in said:
        assert not technical.search(sentence), sentence
