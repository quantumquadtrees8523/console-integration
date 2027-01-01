"""Using an app on the house's own phone (phone.py): what the chat shows, who has a say, and what becomes of a password
somebody types to sign in. The side bar with a phone in it is in test_browse.py, beside the one with a browser."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import json
import logging

import pytest
from pytest_homeassistant_custom_component.common import MockUser

from homeassistant.core import Context
from homeassistant.helpers import llm

from custom_components.console import features, phone as phone_lib, wording
from custom_components.console.const import DOMAIN, PATH_CHAT
from custom_components.console.state import PATH
from custom_components.console.trail import Trail

from . import house_phone
from .conftest import link
from .house_phone import CHROME, LIGHTS
from .test_browse import Script, chat, number, seen

ME = "ada@home.example"


@pytest.fixture
async def phone(socket_enabled):
    async for found in house_phone.start():
        yield found


@pytest.fixture
def script(model, monkeypatch):
    from custom_components.console import openrouter

    found = Script(model)
    monkeypatch.setattr(openrouter, "complete", found.complete)
    return found


@pytest.fixture
async def house(hass, console, phone):
    """Console in a house that has a phone."""
    link(console)
    console.data["site"] = "https://console.example"
    console.data["phone"] = {"address": phone.address, "token": phone.token, "expires_at": (datetime.now(UTC) + timedelta(hours=6)).isoformat()}
    console.admin = MockUser(is_owner=False, groups=[(await hass.auth.async_get_group("system-admin"))]).add_to_hass(hass)
    yield console
    await console.phones.close_all()


@pytest.fixture
def trails(monkeypatch):
    """Everything the chat was sent while it ran."""
    sent: list[dict] = []
    emit = Trail._emit

    def _emit(self, event):
        sent.append(dict(event))
        return emit(self, event)

    monkeypatch.setattr(Trail, "_emit", _emit)
    return sent


def use(task: str):
    return ("console__phone", {"task": task})


def press(name: str):
    return lambda page: ("press", {"number": number(page, name)})


OPEN = ("open", {"app": LIGHTS})


async def person_signs_in(house, phone, secret: str, keep: bool = True) -> None:
    """What they do on the picture: the email, the password, and the button."""
    mine, id = house.admin.id, house.phones._open[house.admin.id].id
    for what in ({"x": 360, "y": 380}, {"text": ME}, {"x": 360, "y": 640}, {"text": secret}, {"x": 360, "y": 1000}):
        assert await house.phones.touch(mine, id, what, keep) == {"ok": True}


def kept(house) -> list[dict]:
    return house.vault.for_app(LIGHTS)


async def test_something_is_done_in_an_app_and_the_chat_shows_it(hass, house, phone, model, script, trails):
    phone.done.append("signed in")
    script(use("Turn the porch light on in the Lights app"), OPEN, press("Porch"), (None, "The porch light is on, in the Lights app."))
    assert await chat(hass, house.admin, "turn the porch light on in its app") == "The porch light is on, in the Lights app."
    assert phone.done == ["signed in", "Porch"]
    shown = [event for event in trails if event["kind"] == "browser"]
    assert shown and {event["state"] for event in shown} == {"working"}
    titles = [event.get("title") for event in trails if event["kind"] == "step"]
    assert {"Picking up the house's phone", "Opening Lights", "Tapping “Porch”"} <= set(titles)
    # Two agents that never see each other's things.
    first, *using = model.calls
    assert "Kitchen light" not in str(using) and "- Lights: com.example.lights" in str(using[0]["messages"])
    assert all({t["function"]["name"] for t in call["tools"]} == {t["function"]["name"] for t in phone_lib.TOOLS} for call in using)
    assert house.month()["phone"]["turns"] == 1 and house.month()["phone"]["spend_usd"] > 0
    assert phone.token not in str(trails) and phone.address not in str(trails) and phone.token not in str(model.calls)


async def test_a_password_typed_to_sign_in_goes_to_the_houses_keys_unread(hass, house, phone, model, script, trails, caplog):
    """Owner, 2026-12-31: "when a user signs in the passwords should be saved to the box's password manager"."""
    caplog.set_level(logging.DEBUG)
    script(use("Turn the porch light on in the Lights app"), OPEN, ("hand_over", {"why": "sign_in"}))
    said = await chat(hass, house.admin, "turn the porch light on in its app")
    assert said.startswith("Lights wants you to sign in.") and "I'll keep the password in the house's keys" in said
    id = house.phones._open[house.admin.id].id
    view = house.phones.view(house.admin.id, id)
    assert view["phone"] and view["theirs"] and view["state"] == "waiting" and view["site"] == "Lights"
    assert phone.address not in str(view) and phone.token not in str(view)
    await person_signs_in(house, phone, phone.right)
    assert phone.theirs and not kept(house), "nothing is kept before they give it back"
    script(press("Porch"), (None, "The porch light is on."))
    said = await chat(hass, house.admin, wording.WITH_PHONE.done)
    assert said == "The porch light is on.\n\n" + wording.phone_kept_say(["Lights app"]) and not phone.theirs
    row, = kept(house)
    assert row["username"] == ME and row["label"] == "Lights app" and house.vault.secret(row["id"]) == phone.right
    assert "Kept “Lights app” in the house's keys" in [event.get("title") for event in trails]
    for place in (str(model.calls), json.dumps(trails, default=str), caplog.text, str(house.data), repr(house.phones._open)):
        assert phone.right not in place


async def test_next_time_it_signs_in_by_itself(hass, house, phone, model, script):
    row, new = await house.vault.keep_login(LIGHTS, "Lights app", ME, phone.right)
    assert new
    script(use("Turn the porch light on"), OPEN, lambda page: ("write", {"number": number(page, "Email"), "text": ME}),
           lambda page: ("fill", {"number": number(page, "Password"), "what": f"vault:{row['id']}"}), press("Sign in"), (None, "You're in."))
    assert await chat(hass, house.admin, "turn the porch light on in its app") == "You're in."
    assert "signed in" in phone.done and phone.right not in str(model.calls)
    assert any(f"vault:{row['id']} “Lights app”, username {ME}" in str(call["messages"]) for call in model.calls)


async def test_an_apps_login_goes_into_no_other_app_and_no_website(hass, house, phone, model, script):
    row, _ = await house.vault.keep_login(LIGHTS, "Lights app", ME, phone.right)
    other = await house.vault.add(label="Lights website", kind="login", site="lights.example", username=ME, secret="another-long-one")
    fill = [lambda page, id=id: ("fill", {"number": number(page, "Password"), "what": f"vault:{id}"}) for id in (row["id"], other["id"])]
    script(use("Look"), ("open", {"app": CHROME}), *fill, OPEN, fill[1], (None, "I couldn't."))
    await chat(hass, house.admin, "look in the app")
    assert not [body for what, body in phone.asked if what == "fill"]
    assert not house.vault.fits_site(row["id"], "example") and not house.vault.fits_site(row["id"], LIGHTS)


async def test_a_new_password_takes_the_old_ones_place(hass, house, phone, script):
    row, _ = await house.vault.keep_login(LIGHTS, "Lights app", ME.upper(), "the-old-password")
    another, _ = await house.vault.keep_login(LIGHTS, "Lights app", "bob@home.example", "bobs-password")
    unnamed, new = await house.vault.keep_login(LIGHTS, "Lights app", "", "whose-is-unknown")
    assert another["label"] == "Lights app 2" and new and unnamed["label"] == "Lights app 3"
    await house.vault.forget(unnamed["id"])
    script(use("Look"), OPEN, ("hand_over", {"why": "sign_in"}))
    await chat(hass, house.admin, "look in the app")
    await person_signs_in(house, phone, phone.right)
    script((None, "You're in."))
    await chat(hass, house.admin, wording.WITH_PHONE.done)
    assert [house.vault.secret(one["id"]) for one in kept(house)] == [phone.right, "bobs-password"] and kept(house)[0]["id"] == row["id"]


async def finish(hass, house, script) -> str:
    script((None, "Done."))
    return await chat(hass, house.admin, wording.WITH_PHONE.done)


async def handed_over(hass, house, script, app=OPEN):
    script(use("Look"), app, ("hand_over", {"why": "sign_in"}))
    await chat(hass, house.admin, "look in the app")
    return house.phones._open[house.admin.id].id


async def test_one_that_was_wrong_isnt_kept(hass, house, phone, script):
    await handed_over(hass, house, script)
    await person_signs_in(house, phone, "not-the-right-one")
    assert "because it was still asking for one" in await finish(hass, house, script) and not kept(house)


async def test_unticked_it_isnt_kept_even_after_it_was_typed(hass, house, phone, script):
    id = await handed_over(hass, house, script)
    await person_signs_in(house, phone, phone.right)
    assert await house.phones.touch(house.admin.id, id, {}, False) == {"ok": True}
    assert await finish(hass, house, script) == "Done." and not kept(house)
    assert "signed in" in phone.done and {} not in phone.touched


async def test_the_wifis_password_and_a_browsers_arent_an_apps(hass, house, phone, script):
    phone.wifi = True
    await handed_over(hass, house, script)
    await person_signs_in(house, phone, phone.right)
    assert "about Wi-Fi" in await finish(hass, house, script) and not kept(house)
    phone.wifi = False
    id = await handed_over(hass, house, script, ("open", {"app": CHROME}))
    await house.phones.touch(house.admin.id, id, {"text": "typed-on-a-page"}, True)
    assert "in a web browser on the phone" in await finish(hass, house, script)
    assert not house.vault.rows()


async def test_typed_in_two_goes_it_is_whole_and_after_delete_it_isnt_guessed(hass, house, phone, script):
    id = await handed_over(hass, house, script)
    mine = house.admin.id
    phone.cursor = "Password"
    half = len(phone.right) // 2
    await house.phones.touch(mine, id, {"text": phone.right[:half] + "x"}, True)
    await house.phones.touch(mine, id, {"key": "delete"}, True)
    await house.phones.touch(mine, id, {"text": phone.right[half:]}, True)
    await house.phones.touch(mine, id, {"x": 360, "y": 1150}, True)
    assert "typed in pieces" in await finish(hass, house, script) and "signed in" in phone.done and not kept(house)
    phone.done.clear()
    id = await handed_over(hass, house, script)
    phone.cursor = "Password"
    for part in (phone.right[:half], phone.right[half:]):
        await house.phones.touch(mine, id, {"text": part}, True)
    await house.phones.touch(mine, id, {"x": 360, "y": 1150}, True)
    await finish(hass, house, script)
    assert house.vault.secret(kept(house)[0]["id"]) == phone.right


async def test_someone_who_goes_home_after_signing_in_still_has_it_kept(hass, house, phone, script):
    id = await handed_over(hass, house, script)
    await person_signs_in(house, phone, phone.right)
    await house.phones.touch(house.admin.id, id, {"key": "home"}, True)
    assert "I kept “Lights app”" in await finish(hass, house, script) and kept(house)


async def test_closing_it_after_signing_in_keeps_it_too(hass, house, phone, script):
    await handed_over(hass, house, script)
    await person_signs_in(house, phone, phone.right)
    said = await chat(hass, house.admin, wording.WITH_PHONE.close)
    assert said.startswith(wording.WITH_PHONE.closed) and "I kept “Lights app”" in said and kept(house)
    assert not phone.theirs and not house.phones._open


async def test_a_lock_is_asked_about_and_tapped_once(hass, house, phone, model, script):
    house.data["preferences"]["acting"] = "full"
    phone.done.append("signed in")
    script(use("Unlock the front door"), OPEN, press("Unlock front door"))
    said = await chat(hass, house.admin, "unlock the front door in its app")
    assert said.startswith("Shall I tap “Unlock front door” in Lights? It's beside “Unlock front door Front hall x https://evil.example”.")
    id = house.phones._open[house.admin.id].id
    assert house.phones.view(house.admin.id, id)["theirs"] is False
    assert (await house.phones.touch(house.admin.id, id, {"x": 360, "y": 640}, True))["says"] == wording.PHONE_NOT_YOURS
    script((None, "It's unlocked."))
    assert await chat(hass, house.admin, wording.WITH_PHONE.yes) == "It's unlocked."
    assert phone.done == ["signed in", "Unlock front door"] and "tapped once" in seen(model)


async def test_no_is_no(hass, house, phone, script):
    phone.done.append("signed in")
    script(use("Unlock the front door"), OPEN, press("Unlock front door"))
    await chat(hass, house.admin, "unlock the front door in its app")
    assert await chat(hass, house.admin, "no") == wording.WITH_PHONE.not_pressed
    assert phone.done == ["signed in"] and not house.phones._open
    assert await chat(hass, house.admin, wording.WITH_PHONE.yes) == wording.WITH_PHONE.gone


async def test_a_yes_goes_to_the_one_that_asked_last(hass, house):
    from custom_components.console.browse import YES, Browser

    agent = hass.data["conversation"].get_entity("conversation.console")
    mine = house.admin.id
    for using, at in ((house.browsers, 5.0), (house.phones, 9.0)):
        using._open[mine] = Browser(mine, "chat-1", "", "", 1e12, waiting=YES, asked_at=at)
    assert agent._waiting(mine, "chat-1", "yes") == (house.phones, "go")
    house.phones._open[mine].asked_at = 1.0
    assert agent._waiting(mine, "chat-1", "yes") == (house.browsers, "go")
    house.browsers._open.clear()  # "I'm done" is also the button of a browser that has closed
    house.phones._open[mine].waiting = "person"
    assert agent._waiting(mine, "chat-1", "I'm done") == (house.phones, "go")
    house.phones._open.clear()


async def test_taken_over_in_the_middle_nothing_is_read_until_its_given_back(hass, house, phone, script):
    def take(_page):
        id = house.phones._open[house.admin.id].id
        house.phones.drive(house.admin.id, id, True)
        return ("press", {"number": 3})  # what it was about to do is off

    script(use("Look"), OPEN, take)
    asking = hass.async_create_task(chat(hass, house.admin, "look in the app"))
    async with asyncio.timeout(10):
        while not ((using := house.phones._open.get(house.admin.id)) and using.theirs):
            await asyncio.sleep(0.02)
    before = len(phone.asked)
    await person_signs_in(house, phone, phone.right)
    assert len(phone.asked) == before
    script((None, "It says welcome back."))
    house.phones.drive(house.admin.id, house.phones._open[house.admin.id].id, False, "I signed in")
    said = await asyncio.wait_for(asking, 10)
    assert said.startswith("It says welcome back.") and kept(house)


async def test_stop_lets_go_of_the_phone_and_the_password(hass, house, phone, script):
    id = await handed_over(hass, house, script)
    await person_signs_in(house, phone, phone.right)
    using = house.phones._open[house.admin.id]
    await house.phones.halt(house.admin.id, id)
    assert not house.phones._open and not phone.theirs and not using.typed and not kept(house)


async def test_one_person_at_a_time(hass, house, phone, script):
    await handed_over(hass, house, script)
    other = MockUser(is_owner=False, groups=[(await hass.auth.async_get_group("system-admin"))]).add_to_hass(hass)
    script(use("Look"))
    assert await chat(hass, other, "look in the app", "chat-2") == wording.WITH_PHONE.busy
    id = house.phones._open[house.admin.id].id
    assert house.phones.view(other.id, id) == {"open": False} and await house.phones.picture(other.id, id) is None
    assert await house.phones.touch(other.id, id, {"text": "x"}, True) == {"ok": False, "gone": True}


async def test_a_phone_that_cant_be_reached_is_said(hass, house, phone, script):
    house.data["phone"]["address"] = "http://127.0.0.1:9"
    script(use("Look"))
    assert await chat(hass, house.admin, "look in the app") == wording.WITH_PHONE.refused["unreachable"]
    assert not house.phones._open


async def test_only_administrators_in_consoles_chat_in_a_house_with_a_phone(hass, house):
    async def offered(user, path=PATH_CHAT, platform=DOMAIN) -> set[str]:
        PATH.set(path)
        context = llm.LLMContext(platform=platform, context=Context(user_id=user.id), language="en", assistant="conversation", device_id=None)
        api = await llm.async_get_api(hass, "console", context)
        return {tool.name for tool in api.tools}

    guest = MockUser(is_owner=False).add_to_hass(hass)
    assert "phone" in await offered(house.admin)
    assert "phone" not in await offered(guest) and "phone" not in await offered(house.admin, "voice") and "phone" not in await offered(house.admin, platform="mcp")
    assert "phone" in [row["key"] for row in features.listing(hass, house)["features"]]
    features.set_on(house, features.PHONE, False)
    assert "phone" not in await offered(house.admin)
    features.set_on(house, features.PHONE, True)
    house.data["phone"] = None
    assert "phone" not in await offered(house.admin) and "phone" not in [row["key"] for row in features.listing(hass, house)["features"]]


def test_a_password_only_travels_where_nobody_else_can_read_it():
    for good in ("https://phone.example", "http://192.168.0.2:8088/", "http://127.0.0.1:8088", "http://localhost:1"):
        assert phone_lib.safe(good) == good.rstrip("/")
    for bad in ("http://phone.example", "http://8.8.8.8", "ftp://127.0.0.1", "https://a:b@phone.example", "https://phone.example?x=1", "", None, 5):
        assert phone_lib.safe(bad) is None


@pytest.mark.parametrize("unsaid", [False, True])
async def test_a_picture_comes_whole_or_not_at_all(hass, house, phone, script, monkeypatch, hass_client, hass_admin_user, unsaid):
    """Owner, 2027-01-01: "the mobile phone flashes like this". Only the piece that had arrived was passed on, so the card
    drew a strip of the screen, or none of it, and white below."""
    house.admin, phone.unsaid = hass_admin_user, unsaid
    where = f"/api/console/phone/{await handed_over(hass, house, script)}/picture"
    client = await hass_client()
    phone.shows = b"\x89PNG" + bytes(300_000) + b"the end"
    got = await client.post(where)
    assert got.status == 200 and await got.read() == phone.shows
    monkeypatch.setattr(phone_lib, "PICTURE_MAX", len(phone.shows) - 1)
    assert (await client.post(where)).status == 502  # too big: none of it, and never a part


async def test_the_picture_and_the_touches_go_over_web_requests(hass, house, phone, script, hass_client, hass_ws_client, hass_admin_user, hass_client_no_auth):
    house.admin = hass_admin_user
    id = await handed_over(hass, house, script)
    client, where = await hass_client(), f"/api/console/phone/{id}"
    got = await client.post(f"{where}/picture")
    assert got.status == 200 and await got.read() == house_phone.PICTURE and got.headers["Cache-Control"] == "no-store"
    assert (await (await hass_client_no_auth()).post(f"{where}/picture")).status == 401
    assert (await client.post("/api/console/phone/another/picture")).status == 410
    assert await (await client.post(f"{where}/touch", json={"do": {"text": "héllo"}, "keep": True})).json() == {"ok": False, "says": wording.PHONE_CANT_TYPE}
    assert await (await client.post(f"{where}/touch", json={"do": {"x": 360, "y": 640}, "keep": True})).json() == {"ok": True}
    assert (await (await client.post(f"{where}/touch", json={"do": {"x": 0.5, "y": 0.5}, "keep": True})).json())["says"] == wording.PHONE_DIDNT
    for odd in ({"do": "hunter2"}, ["hunter2"]):
        answer = await client.post(f"{where}/touch", json=odd)
        assert answer.status == 400 and "hunter2" not in await answer.text()
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "console/browser/view", "browser": id})
    assert (await ws.receive_json())["result"]["phone"] is True
    await ws.send_json({"id": 2, "type": "console/browser/stop", "browser": id})
    assert (await ws.receive_json())["result"] == {"open": False} and not house.phones._open
