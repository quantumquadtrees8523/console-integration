"""Onboarding: Sunrise's welcome, offered once in the chat card and run by the cloud agent."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockUser

from homeassistant.helpers import llm

from custom_components.console import knows

from .conftest import ask, link


class _Store:
    """Sunrise's memory, as far as Console reads it."""

    def __init__(self) -> None:
        self.files: list[dict] = []

    def memory_list(self) -> list[dict]:
        return self.files


async def test_a_new_house_is_offered_the_welcome_once(hass, console, hass_ws_client, monkeypatch):
    store = _Store()
    monkeypatch.setattr(knows, "sunrise_store", lambda hass: store)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "console/status"})
    first = (await ws.receive_json())["result"]["onboarding"]
    assert first == {"available": True, "offered": False, "state": "new", "progress": "", "done": False, "stage": 0, "by": None}

    await ws.send_json({"id": 2, "type": "console/onboarding/offered"})
    assert (await ws.receive_json())["success"] is True
    await ws.send_json({"id": 3, "type": "console/status"})
    assert (await ws.receive_json())["result"]["onboarding"]["offered"] is True


async def test_progress_is_read_from_sunrises_own_note(hass, console, monkeypatch):
    store = _Store()
    monkeypatch.setattr(knows, "sunrise_store", lambda hass: store)
    store.files = [{"name": "onboarding.md", "first_line": "Onboarding: stage 1 of 4 done, 2026-11-26"}]
    seen = await knows.onboarding(hass, console)
    assert seen["state"] == "started" and seen["done"] is False and "stage 1 of 4" in seen["progress"]
    store.files = [{"name": "onboarding.md", "first_line": "Onboarding: finished, 2026-11-27"}]
    assert (await knows.onboarding(hass, console))["done"] is True


async def test_without_sunrise_there_is_no_welcome_to_offer(hass, console):
    assert (await knows.onboarding(hass, console))["available"] is False


class _GetSkill(llm.Tool):
    name = "get_skill"
    description = "Read a skill"

    async def async_call(self, hass, tool_input, llm_context):
        return llm.ToolResult(data={"name": tool_input.tool_args["name"], "body": "Stage 1: learn the house."}, error=False)


class _Sunrise(llm.API):
    def __init__(self, hass):
        super().__init__(hass=hass, id="sunrise", name="Sunrise")

    async def async_get_api_instance(self, llm_context):
        return llm.APIInstance(api=self, api_prompt="If memory has no onboarding.md, offer welcome first.", llm_context=llm_context, tools=[_GetSkill()])


async def test_show_me_around_has_the_cloud_agent_follow_the_welcome_skill(hass, console, model):
    link(console)
    llm.async_register_api(hass, _Sunrise(hass))
    model.call_tool("sunrise__get_skill", {"name": "welcome"})
    model.say("Welcome. First I'll learn your house. How many people live here? [[setup]]")
    reply = await ask(hass, "Show me around.")
    assert reply == "Welcome. First I'll learn your house. How many people live here?"
    assert model.calls[0]["effort"] == "low"  # never the thinking-off route
    system = model.calls[0]["messages"][0]["content"]
    assert "call get_skill for\nthe skill named welcome" in system
    assert "Stage 1: learn the house." in model.calls[1]["messages"][-1]["content"]
    assert console.summary()["by_category"]["setup"] == 1


async def test_the_relay_can_ask_whether_a_grant_is_this_houses(hass, console, hass_client, hass_access_token, hass_read_only_access_token):
    client = await hass_client()
    grant = hass.auth.async_validate_access_token(hass_access_token)
    mine = await client.get(f"/api/console/relay/token?iss={grant.id}")
    assert (await mine.json()) == {"known": True}
    other = await client.get("/api/console/relay/token?iss=" + "f" * 32)
    assert (await other.json()) == {"known": False}
    assert (await (await client.get("/api/console/relay/token")).json()) == {"known": False}
    reader = await hass_client(hass_read_only_access_token)
    assert (await reader.get(f"/api/console/relay/token?iss={grant.id}")).status == 403


# --- one person sets the house up at a time (BUILD.md, 3; owner, 2026-12-30) ------------------------------


async def _status(client) -> dict:
    await client.send_json_auto_id({"type": "console/status"})
    return (await client.receive_json())["result"]["onboarding"]


async def _hold(client, **more) -> dict:
    await client.send_json_auto_id({"type": "console/onboarding/hold", **more})
    return (await client.receive_json())["result"]


@pytest.fixture
def robin(hass):
    """Another person who looks after the house, and their own way in."""
    from homeassistant.auth.models import Credentials  # noqa: PLC0415

    user = MockUser(name="Robin", is_owner=False, groups=[]).add_to_hass(hass)
    user.groups = [hass.auth._store._groups["system-admin"]]  # noqa: SLF001
    user.credentials.append(Credentials(id="robin", auth_provider_type="homeassistant", auth_provider_id=None, data={"username": "robin"}, is_new=False))
    return user


async def _token(hass, user) -> str:
    refresh = await hass.auth.async_create_refresh_token(user, "https://example.com", credential=user.credentials[0])
    return hass.auth.async_create_access_token(refresh)


async def test_the_welcome_is_one_persons_at_a_time_and_another_admin_can_take_it_over(hass, console, hass_ws_client, hass_admin_user, robin, monkeypatch):
    store = _Store()
    monkeypatch.setattr(knows, "sunrise_store", lambda hass: store)
    hass_admin_user.name = "Sam"
    sam, other = await hass_ws_client(hass), await hass_ws_client(hass, await _token(hass, robin))

    began = await _hold(sam)
    assert began == {"ok": True, "took_over": False, "stage": 0, "say": "Show me around."}
    kept = console.data["onboarding"]
    assert (kept["by"], kept["name"], kept["stage"], kept["offered"]) == (hass_admin_user.id, "Sam", 0, True) and kept["at"]
    assert (await _status(sam))["by"] == {"name": "Sam", "you": True}
    assert (await _hold(sam))["ok"] is True  # going on with their own is always fine

    # The other admin sees who has it, and isn't let in by asking again.
    assert (await _status(other))["by"] == {"name": "Sam", "you": False}
    assert await _hold(other) == {"ok": False, "by": {"name": "Sam", "you": False}, "why": "Sam is setting this house up."}
    assert console.data["onboarding"]["by"] == hass_admin_user.id

    # Sam got through two stages, then Robin takes over: it carries on from the stage Sunrise's note has.
    store.files = [{"name": "onboarding.md", "first_line": "Onboarding: stage 2 of 4 done, 2026-12-30"}]
    took = await _hold(other, take_over=True)
    assert took == {"ok": True, "took_over": True, "stage": 2, "say": "Pick up the welcome where it stopped, after stage 2.",
                    "said": "You're setting the house up now. It carries on from where it was."}
    kept = console.data["onboarding"]
    assert (kept["by"], kept["name"], kept["stage"]) == (robin.id, "Robin", 2)
    assert (await _status(sam))["by"] == {"name": "Robin", "you": False} and (await _status(other))["by"]["you"] is True
    assert await _hold(sam) == {"ok": False, "by": {"name": "Robin", "you": False}, "why": "Robin is setting this house up."}

    # A hold never ends by itself, only with the welcome: once Sunrise's note says finished, nobody holds it.
    store.files = [{"name": "onboarding.md", "first_line": "Onboarding: finished, 2026-12-31"}]
    seen = await _status(sam)
    assert seen["by"] is None and seen["done"] is True and console.data["onboarding"]["by"] is None
    assert (await _hold(sam))["ok"] is False


async def test_the_welcome_is_offered_only_to_the_people_who_look_after_the_house(hass, console, hass_ws_client, hass_read_only_access_token, monkeypatch):
    monkeypatch.setattr(knows, "sunrise_store", lambda hass: _Store())
    member = await hass_ws_client(hass, hass_read_only_access_token)
    seen = await _status(member)
    assert seen["available"] is False and seen["by"] is None  # no offer, and no word of who is setting it up
    await member.send_json_auto_id({"type": "console/onboarding/hold"})
    assert (await member.receive_json())["error"]["code"] == "unauthorized"
    assert console.data["onboarding"]["by"] is None
    assert (await _status(await hass_ws_client(hass)))["available"] is True


async def test_who_is_setting_the_house_up_never_leaves_the_box(hass, console, hass_ws_client, hass_admin_user, monkeypatch):
    from custom_components.console import status  # noqa: PLC0415

    monkeypatch.setattr(knows, "sunrise_store", lambda hass: _Store())
    hass_admin_user.name = "Sam"
    assert (await _hold(await hass_ws_client(hass)))["ok"]
    told = status.status(hass, console)  # what the relay is given
    assert told["onboarding"] == {"offered": True, "done": False} and "Sam" not in str(told) and hass_admin_user.id not in str(told)


async def test_someone_who_left_no_longer_holds_the_welcome(hass, console, hass_ws_client, robin, monkeypatch):
    monkeypatch.setattr(knows, "sunrise_store", lambda hass: _Store())
    assert (await knows.hold_onboarding(hass, console, robin))["ok"] and console.data["onboarding"]["name"] == "Robin"
    await hass.auth.async_remove_user(robin)
    sam = await hass_ws_client(hass)
    assert (await _status(sam))["by"] is None and (await _hold(sam))["took_over"] is False
