"""Music with nothing to set up (music_setup.py): the Music Assistant a box comes with is found at the box's
own address and linked to Home Assistant by Console, with nothing asked of anyone and nothing secret written
to a log. A house that has its own account there is left alone. A box with no music hears nothing about it.

The server is a stand-in (tests/music_server.py), and so is Home Assistant's own music_assistant setup: the
real one needs Music Assistant's client, which isn't installed here."""

from __future__ import annotations

import logging

import probatio as vol
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
from homeassistant.components import frontend
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.setup import async_setup_component

from homeassistant.components.lovelace.const import LOVELACE_DATA

from custom_components.console import catalog, dashboard, music, music_app, music_setup, music_spotify, wording
from custom_components.console.const import DOMAIN

from .music_server import HERE, SHIPPED, Server, console, entries, found_on_the_network, home_assistants_setup, looked, owner

REAL_GAPS_S = music_setup.GAPS_S  # before a test shortens them


@pytest.fixture
def its_setup(hass):
    """Home Assistant's music_assistant integration, standing in."""
    with home_assistants_setup(hass) as flow:
        yield flow


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """The tries after the first come at once, and two of them."""
    monkeypatch.setattr(music_setup, "GAPS_S", (0, 0))
    monkeypatch.setattr(music_app, "LINK_GAP_S", 0)


def said(hass: HomeAssistant, caplog) -> list[str]:
    """Anything a person could have read: a notification, a page waiting for them, a line in the log."""
    notes = [state.entity_id for state in hass.states.async_all("persistent_notification")]
    pages = [flow["handler"] for flow in hass.config_entries.flow.async_progress()]
    lines = [r.getMessage() for r in caplog.records if r.levelno >= logging.INFO and "music" in r.name]
    return notes + pages + lines


async def test_the_music_a_box_comes_with_is_found_and_linked_with_nothing_asked(hass, aioclient_mock, its_setup, hass_storage, caplog):
    caplog.set_level(logging.DEBUG)
    its_setup.server = server = Server(aioclient_mock)
    sam = await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.LINKED
    (entry,) = entries(hass)
    assert entry.data["url"] == HERE  # the box's own address, typed by nobody
    assert server.tokens[entry.data["token"]] == "Home Assistant"  # a token made for Home Assistant, not a person's sign-in
    # Its first account is the owner's, under the name their house login has, with a password nobody chose.
    (first,) = [body for path, body in server.sent if path == "/setup"]
    assert first["username"] == "sam" and first["display_name"] == "Sam" and len(first["password"]) >= 24
    assert server.onboard_done  # its welcome pages are nobody's to click through
    # It is connected to Home Assistant, at the box's own address, with a token of the owner's made for that.
    assert server.plugin["url"].startswith("http://127.0.0.1:") and server.plugin["verify_ssl"] is False
    held = hass.auth.async_validate_access_token(server.plugin["token"])
    assert held.user.id == sam.id and held.client_name == "Music Assistant (Console)"
    assert server.linked  # which turns on its "sign in with Home Assistant"
    # The Music page is there now, with no restart.
    panel = hass.data[frontend.DATA_PANELS][music_app.PANEL_URL]
    assert panel.sidebar_title == "Music" and panel.require_admin
    # Nobody was asked or told anything, and nothing secret was written down where it can be read.
    assert said(hass, caplog) == ["Console: this box's music is linked to the house"]
    written = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("pytest_homeassistant"))  # not the test's own storage
    for secret in (first["password"], *server.tokens, server.plugin["token"]):
        assert secret not in written
    kept = hass_storage["console_music"]["data"]
    assert kept["ours"] and kept["login"]["username"] == "sam" and kept["server"] == "stand-in"


async def test_music_is_a_tab_of_home_for_those_who_manage_the_house(hass, aioclient_mock, its_setup, hass_admin_user):
    """In the one menu, for the people who manage the house, since the page is theirs only, and only where the house
    has music."""
    its_setup.server = Server(aioclient_mock, up=False)
    await owner(hass)
    linker = await console(hass)
    data = hass.data[DOMAIN]
    assert (await dashboard.ensure(hass, data))["ok"]

    def tabs(config) -> list[dict]:
        return [view for view in config["views"] if view["path"] == "console-music"]

    board = hass.data[LOVELACE_DATA].dashboards[dashboard.URL_PATH]
    assert tabs(await board.async_load(False)) == [] and tabs(dashboard.build(hass, [hass_admin_user.id])) == []

    its_setup.server.up = True  # the music a box comes with answers, and is linked
    assert await linker.ensure() == music_setup.LINKED
    config = await board.async_load(False)
    (tab,) = tabs(config)  # Home was brought up to date with it
    assert tab["title"] == "Music" and {"user": hass_admin_user.id} in tab["visible"] and tab["cards"] == [{"type": "custom:console-music-card"}]
    assert [v["title"] for v in config["views"] if not v.get("subview")] == ["Console", "Home", "Add", "Music", "Console settings"]
    assert not tabs(dashboard.build(hass, []))  # nobody to show it to: not drawn
    panel = hass.data[frontend.DATA_PANELS][music_app.PANEL_URL]
    assert not panel.show_in_sidebar and panel.config["tab"] == "/console-home/console-music" and panel.require_admin
    assert panel.config["words"] and panel.config["_panel_custom"]["name"] == "console-music-panel"


# --- only a box that was shipped with its music (a security review, 2026-12-31) ---------------------------
# Linking hands whatever answers at the box's own address a long-lived Home Assistant token for the owner. So it
# happens by itself only where the box's own configuration.yaml says the box was shipped with its music.

NOT_SHIPPED = [
    {},  # no `console:` line at all
    {DOMAIN: None},  # a bare `console:`, with nothing under it
    {DOMAIN: {}},
    {DOMAIN: {"music": None}},
    {DOMAIN: {"music": True}},
    {DOMAIN: {"music": "yes"}},
    {DOMAIN: {"music": "Shipped"}},
    {DOMAIN: {"something": "else"}},
]


def long_lived(hass: HomeAssistant) -> list[str]:
    """Every long-lived Home Assistant token there is, by its name."""
    return [token.client_name for user in hass.auth._store._users.values() for token in user.refresh_tokens.values()
            if token.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN]


@pytest.mark.parametrize("config", NOT_SHIPPED, ids=str)
async def test_a_box_that_was_not_shipped_with_music_links_nothing_by_itself_and_makes_no_token(hass, aioclient_mock, its_setup, hass_client, hass_storage, caplog, config):
    """Something answers at the box's own address in Music Assistant's shape, ready for its first account, on a house
    with an owner. Without the mark, Console never asks it anything and gives it nothing: at its start, when a person
    is added, when music is asked for, when another look is asked for, and when its tile is tapped."""
    its_setup.server = server = Server(aioclient_mock)
    sam = await owner(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    assert await async_setup_component(hass, DOMAIN, config)  # as Home Assistant reads configuration.yaml at its start
    entry = MockConfigEntry(domain=DOMAIN, title="Console", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)  # a slip in that file doesn't stop Console
    await hass.async_block_till_done()
    linker = music_setup.of(hass)
    assert linker._task is None and linker.state is None  # nothing was even looked for

    await owner(hass, "robin", "Robin")  # a person is added
    await hass.async_block_till_done()
    with pytest.raises(music.Refused) as told:  # music is asked for
        await music.run(hass, {"op": "search", "query": "jazz"})
    assert str(told.value) == wording.MUSIC_NOT_YET[None]
    page = await hass_client()
    assert await (await page.post("/api/console/music/setup")).json() == {"state": music_setup.ABSENT}  # another look is asked for
    assert await linker.put_back() == music_setup.ABSENT  # its tile is tapped
    assert not await music_spotify.takes(hass, "spotify")

    assert aioclient_mock.call_count == 0 and server.sent == []  # it was never asked a thing
    assert server.users == {} and server.tokens == {} and server.plugin is None and server.codes == []
    assert long_lived(hass) == [] and not sam.refresh_tokens  # no token of Home Assistant's was made for anyone
    assert not entries(hass) and music_app.PANEL_URL not in hass.data.get(frontend.DATA_PANELS, {})
    assert "console_music" not in hass_storage and said(hass, caplog) == []  # and nothing was kept, or said


def test_only_one_spelling_says_shipped():
    assert music_setup.says_shipped({"music": "shipped"}) and music_setup.says_shipped(SHIPPED[DOMAIN])
    for other in (None, {}, {"music": None}, {"music": True}, {"music": "yes"}, {"music": "Shipped"}, {"music": ["shipped"]}, "shipped", ["music"], True):
        assert not music_setup.says_shipped(other), other


async def test_with_the_mark_in_its_own_configuration_a_box_links_with_nothing_asked(hass, aioclient_mock, its_setup):
    """The same house, through the same door, with the two lines a shipped box's configuration.yaml has."""
    its_setup.server = server = Server(aioclient_mock)
    await owner(hass)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    assert await async_setup_component(hass, DOMAIN, {DOMAIN: {"music": "shipped"}})
    entry = MockConfigEntry(domain=DOMAIN, title="Console", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert (await looked(hass)).state == music_setup.LINKED
    (linked,) = entries(hass)
    assert linked.data["url"] == HERE and list(server.users) == ["sam"] and long_lived(hass) == [music_app.TOKEN_NAME]


async def test_a_server_that_is_not_the_one_the_box_started_with_is_given_nothing(hass, aioclient_mock, its_setup, hass_storage):
    """A shipped box remembers which server it first saw, before it sends anything. If another one answers there
    later, nothing goes to it: not the first account's password, not a sign-in, not a token."""
    its_setup.server = server = Server(aioclient_mock)
    await owner(hass)
    linker = await console(hass)
    assert linker.state == music_setup.LINKED and hass_storage["console_music"]["data"]["first"] == "stand-in"
    logins, codes, tokens, home = server.asked("/auth/login"), len(server.codes), dict(server.tokens), long_lived(hass)

    server.server_id = "somebody-else"
    hass_storage["console_music"]["data"]["token_at"] = 0  # and the token Home Assistant holds is due to be made again
    linker._kept["token_at"] = 0
    assert await linker.ensure() == music_setup.CHANGED
    assert server.asked("/auth/login") == logins and len(server.codes) == codes and server.tokens == tokens and long_lived(hass) == home
    assert server.commands("auth/token/create") == [{"name": "Home Assistant"}]  # the one from the linking, and no other

    server.server_id = "stand-in"  # the box's own server answers again: it is looked after as before
    assert await linker.ensure() == music_setup.LINKED and len(server.commands("auth/token/create")) == 2


async def test_a_changed_server_is_not_linked_in_the_first_place(hass, aioclient_mock, its_setup):
    """Seen before the house was claimed, and another one there when the owner is made: nothing is linked."""
    its_setup.server = server = Server(aioclient_mock)
    linker = await console(hass)
    assert linker.state == music_setup.WAITING
    sent = len(server.sent)
    server.server_id = "somebody-else"
    await owner(hass)
    await hass.async_block_till_done()
    assert (await looked(hass)).state == music_setup.CHANGED and not entries(hass) and long_lived(hass) == []
    assert [path for path, _ in server.sent[sent:]] == ["/info"] and server.plugin is None
    assert music_setup.not_yet(hass) == wording.MUSIC_NOT_YET["changed"]


async def test_looking_again_changes_nothing(hass, aioclient_mock, its_setup):
    its_setup.server = server = Server(aioclient_mock)
    await owner(hass)
    linker = await console(hass)
    before, tokens = [path for path, _ in server.sent if path != "/info"], dict(server.tokens)

    assert await linker.ensure() == music_setup.LINKED
    linker.watch()
    await looked(hass)
    await hass.auth.async_create_user("Robin")  # another person joins the house: looked at again
    await looked(hass)

    assert [path for path, _ in server.sent if path != "/info"] == before and server.tokens == tokens
    assert len(entries(hass)) == 1 and len(server.users) == 1


async def test_a_house_that_linked_it_by_hand_is_left_as_it_is(hass, aioclient_mock, its_setup):
    """Home Assistant already has a Music Assistant, set up by a person: theirs, wherever it runs."""
    its_setup.server = server = Server(aioclient_mock, users={"dana": "a password of their own"})
    MockConfigEntry(domain="music_assistant", title="Music Assistant", data={"url": "http://ma.test:8095", "token": "theirs"}).add_to_hass(hass)
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.LINKED and server.sent == []  # not even looked at
    assert entries(hass)[0].data == {"url": "http://ma.test:8095", "token": "theirs"}
    assert music_app.PANEL_URL in hass.data[frontend.DATA_PANELS]  # its page, with the one-time button, as before


async def test_music_that_has_an_account_of_its_own_is_left_alone(hass, aioclient_mock, its_setup, hass_storage, caplog):
    """A first account can be made only once. Somebody made this one, and its password is theirs."""
    its_setup.server = server = Server(aioclient_mock, users={"dana": "a password of their own"})
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.THEIRS
    assert server.users == {"dana": "a password of their own"} and not entries(hass)
    assert music_app.PANEL_URL not in hass.data[frontend.DATA_PANELS]
    assert said(hass, caplog) == []
    assert "login" not in hass_storage["console_music"]["data"]  # the password it would have used is kept nowhere
    assert server.asked("/setup") == 1

    assert await linker.ensure() == music_setup.THEIRS
    assert server.asked("/setup") == 1 and server.asked("/auth/login") == 0  # remembered: it isn't knocked on again
    with pytest.raises(music.Refused, match="a sign-in of its own"):
        await music.run(hass, {"op": "search", "query": "jazz"})


async def test_a_box_with_no_music_hears_nothing_about_it(hass, aioclient_mock, its_setup, caplog):
    caplog.set_level(logging.DEBUG)
    its_setup.server = server = Server(aioclient_mock, up=False)
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.ABSENT
    assert [path for path, _ in server.sent] == ["/info"] * 3  # once, and the two tries after: then it stops looking
    assert not entries(hass) and music_app.PANEL_URL not in hass.data[frontend.DATA_PANELS]
    assert said(hass, caplog) == []
    made = [t for u in await hass.auth.async_get_users() for t in u.refresh_tokens.values() if t.client_name == music_app.TOKEN_NAME]
    assert not made  # and no token was made for it


async def test_music_that_is_not_answering_yet_is_tried_again(hass, aioclient_mock, its_setup):
    its_setup.server = server = Server(aioclient_mock, slow=2)
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.LINKED and server.asked("/info") == 3
    assert len(entries(hass)) == 1


async def test_the_tries_have_an_end(hass, aioclient_mock, its_setup, caplog):
    its_setup.server = server = Server(aioclient_mock, slow=99)
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.ABSENT and server.asked("/info") == 3
    assert not entries(hass) and said(hass, caplog) == []
    assert 0 < len(REAL_GAPS_S) <= 8 and sum(REAL_GAPS_S) < 3600  # and so have the real ones, within the hour


async def test_too_late_for_its_first_account_waits_for_the_next_start(hass, aioclient_mock, its_setup, hass_storage, caplog):
    """Music Assistant takes a first account only in its first 15 minutes. After that it is asked again when it,
    or the box, has started again, and until then nobody is told to do anything technical."""
    its_setup.server = server = Server(aioclient_mock, window=False)
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.CLOSED and not server.users and not entries(hass)
    assert said(hass, caplog) == []
    with pytest.raises(music.Refused) as told:
        await music.run(hass, {"op": "search", "query": "jazz"})
    assert str(told.value) == wording.MUSIC_NOT_YET["closed"]
    kept = dict(hass_storage["console_music"]["data"]["login"])

    server.window = True  # it started again
    assert await linker.ensure() == music_setup.LINKED
    assert server.users == {kept["username"]: kept["password"]}  # the same account it meant to make, once
    assert len(entries(hass)) == 1


async def test_a_start_that_was_cut_short_is_picked_up(hass, aioclient_mock, its_setup, hass_storage):
    """The account was made and the box lost power before the rest: what was written first gets back in."""
    login = {"username": "sam", "password": "written-before-it-was-used"}
    hass_storage["console_music"] = {"version": 1, "minor_version": 1, "key": "console_music", "data": {"login": login}}
    its_setup.server = server = Server(aioclient_mock, users={login["username"]: login["password"]}, window=False)
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.LINKED and server.asked("/setup") == 0 and server.asked("/auth/login") == 1
    assert len(entries(hass)) == 1 and server.linked


async def test_a_house_with_no_owner_yet_is_linked_when_one_is_made(hass, aioclient_mock, its_setup):
    its_setup.server = server = Server(aioclient_mock)
    linker = await console(hass)
    # Its first account can't wait for an owner (Music Assistant takes one only in its first minutes): it is the house's.
    assert linker.state == music_setup.WAITING and list(server.users) == ["console"] and not entries(hass)

    server.window = False  # however much later
    await owner(hass, "robin", "Robin")  # the hub makes the owner once the house is claimed
    await hass.async_block_till_done()
    await looked(hass)
    assert linker.state == music_setup.LINKED and list(server.users) == ["console"] and server.asked("/setup") == 1
    assert len(entries(hass)) == 1 and server.linked  # and the owner's house login is how they sign in to it from then on


async def test_a_box_that_loads_console_before_it_is_claimed_makes_the_first_account_in_time(hass, aioclient_mock, its_setup, caplog):
    """`console:` in the box's starting configuration: Console is loaded at every start, set up or not. The one step
    that has a deadline is done then, and nothing else. The rest follows the claim, however late that is."""
    caplog.set_level(logging.DEBUG)
    its_setup.server = server = Server(aioclient_mock)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, DOMAIN, SHIPPED)
    await hass.async_block_till_done()
    linker = await looked(hass)
    assert linker.state == music_setup.WAITING and list(server.users) == ["console"]
    assert not entries(hass) and [path for path, _ in server.sent] == ["/info", "/setup"]  # an account, and nothing else touched
    assert music_app.PANEL_URL not in hass.data.get(frontend.DATA_PANELS, {}) and said(hass, caplog) == []

    server.window = False  # days later the house is claimed: the hub makes the owner, and sets Console up
    await owner(hass, "robin", "Robin")
    await hass.async_block_till_done()
    assert (await looked(hass)).state == music_setup.WAITING and not entries(hass)  # not before Console is set up
    assert (await console(hass)).state == music_setup.LINKED
    assert len(entries(hass)) == 1 and server.asked("/setup") == 1 and music_app.PANEL_URL in hass.data[frontend.DATA_PANELS]
    written = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("pytest_homeassistant"))
    assert server.users["console"] not in written and not any(token in written for token in server.tokens)


async def test_a_house_without_that_line_is_as_before(hass, aioclient_mock, its_setup):
    """Loaded with no `console:` and no entry of its own, Console looks for nothing."""
    Server(aioclient_mock)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert music_setup.of(hass) is None and aioclient_mock.call_count == 0


async def test_an_owner_without_a_usable_name_still_gets_music(hass, aioclient_mock, its_setup):
    its_setup.server = server = Server(aioclient_mock)
    await owner(hass, "j")  # Music Assistant's shortest name is two letters
    linker = await console(hass)
    assert linker.state == music_setup.LINKED and list(server.users) == ["console"]


async def test_home_assistants_own_sign_in_page_is_answered_for_the_person(hass, aioclient_mock, its_setup):
    """Asked from a browser, Home Assistant's setup would send a person to Music Assistant's sign-in page."""
    its_setup.SIGN_IN_PAGE = True
    its_setup.server = server = Server(aioclient_mock)
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.LINKED
    assert server.tokens[entries(hass)[0].data["token"]] == "Home Assistant"
    assert hass.config_entries.flow.async_progress() == []


async def test_a_home_assistant_that_takes_the_address_at_once_is_answered_too(hass, aioclient_mock, its_setup):
    """2026.10.4's first step takes the address it was started with. 2026.12.4's drops it and asks (every other test here)."""
    its_setup.TAKES_ADDRESS_FIRST = True
    its_setup.server = Server(aioclient_mock)
    await owner(hass)
    assert (await console(hass)).state == music_setup.LINKED
    assert entries(hass)[0].data["url"] == HERE and hass.config_entries.flow.async_progress() == []


async def test_nobody_is_offered_the_music_the_box_came_with(hass, aioclient_mock, its_setup):
    """Home Assistant finds the box's own server on the network before Console has linked it (a new box, 2026-12-31:
    it was among "Look what I found!"). It isn't anyone's to add. Somebody else's server still is."""
    its_setup.server = server = Server(aioclient_mock, up=False)
    await owner(hass)
    linker = await console(hass)
    server.up, server.window = True, False  # it answers, and can't be linked yet
    assert await linker.ensure() == music_setup.CLOSED
    await found_on_the_network(hass)
    assert await catalog.found(hass) == []
    other = await found_on_the_network(hass, "a-neighbour", "http://10.0.0.9:8095")
    assert [row["flow_id"] for row in await catalog.found(hass)] == [other]

    server.window = True
    assert await linker.ensure() == music_setup.LINKED  # and linking it takes its page away for good
    assert [flow["flow_id"] for flow in hass.config_entries.flow.async_progress()] == [other]


async def test_before_the_first_look_a_shipped_box_offers_no_music(hass, aioclient_mock, its_setup, monkeypatch):
    its_setup.server = Server(aioclient_mock)
    linker = music_setup.Linker(hass)
    hass.data[music_setup.DATA] = linker
    await found_on_the_network(hass)
    assert len(await catalog.found(hass)) == 1  # a house that wasn't shipped with music: it's a person's to add
    linker.shipped = True
    assert await catalog.found(hass) == []


async def test_music_with_somebodys_own_account_is_still_offered(hass, aioclient_mock, its_setup):
    """Only a person can sign in to that, so its page stays."""
    its_setup.server = Server(aioclient_mock, users={"dana": "a password of their own"})
    await owner(hass)
    assert (await console(hass)).state == music_setup.THEIRS
    flow_id = await found_on_the_network(hass)
    assert [row["flow_id"] for row in await catalog.found(hass)] == [flow_id]


async def test_a_setup_page_nobody_read_is_not_guessed_at(hass, aioclient_mock, its_setup, caplog):
    async def new_page(self, user_input=None):
        return self.async_show_form(step_id="auth", data_schema=vol.Schema({vol.Required("pin"): str}))

    its_setup.async_step_auth = new_page
    its_setup.server = Server(aioclient_mock)
    await owner(hass)
    linker = await console(hass)

    assert linker.state == music_setup.UNSURE and not entries(hass)
    assert hass.config_entries.flow.async_progress() == [] and said(hass, caplog) == []  # nothing left open for a person


async def test_an_older_music_assistant_is_left_to_a_person(hass, aioclient_mock, its_setup):
    its_setup.server = server = Server(aioclient_mock, schema=27)  # from before it had accounts
    await owner(hass)
    linker = await console(hass)
    assert linker.state == music_setup.UNSURE and not entries(hass) and server.asked("/setup") == 0


async def test_asking_for_music_links_it_then(hass, aioclient_mock, its_setup):
    """It wasn't up when Console looked. Someone asks for a song: it is linked first, and then searched."""
    its_setup.server = server = Server(aioclient_mock, up=False)
    await owner(hass)
    linker = await console(hass)
    assert linker.state == music_setup.ABSENT

    async def search(call):
        return {"tracks": [{"name": "So What", "uri": "library://track/1"}]}

    hass.services.async_register("music_assistant", "search", search, supports_response=SupportsResponse.ONLY)
    server.up = True
    found = await music.run(hass, {"op": "search", "query": "so what"})
    assert found["found"] and len(entries(hass)) == 1 and linker.state == music_setup.LINKED


async def test_the_token_home_assistant_holds_is_made_again_before_its_year_is_over(hass, aioclient_mock, its_setup):
    its_setup.server = server = Server(aioclient_mock)
    await owner(hass)
    linker = await console(hass)
    (entry,) = entries(hass)
    first = entry.data["token"]

    assert await linker.ensure() == music_setup.LINKED and entry.data["token"] == first  # not while it's young
    linker._kept["token_at"] -= music_setup.RENEW_S + 1
    assert await linker.ensure() == music_setup.LINKED
    await hass.async_block_till_done()
    assert entry.data["token"] != first and server.tokens[entry.data["token"]] == "Home Assistant"
    assert server.codes  # made by signing in as the owner with their house login, with no password
    assert server.asked("/auth/login") == 0


async def test_asking_for_another_look_is_for_whoever_manages_the_house(hass, aioclient_mock, its_setup, hass_client, hass_read_only_access_token):
    its_setup.server = server = Server(aioclient_mock, window=False)
    await owner(hass)
    await console(hass)
    assert (await (await hass_client(hass_read_only_access_token)).post("/api/console/music/setup")).status == 403
    admin = await hass_client()
    assert await (await admin.post("/api/console/music/setup")).json() == {"state": "closed"}
    server.window = True  # whatever started it again asks for another look
    assert await (await admin.post("/api/console/music/setup")).json() == {"state": "linked"}
