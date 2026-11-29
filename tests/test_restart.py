"""When Home Assistant stops in the middle of a chat turn (CON-62): the question isn't left hanging. As the box
starts, a chat whose last message is the person's gets a plain reply saying it didn't finish, with a Try again that
sends their words again in the same chat. A failed tap on a suggestion is said in Console's own words."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.console import suggestions as S, wording
from custom_components.console.history import ChatHistory

from .conftest import link
from .test_chat import chat


async def restart(hass, console):
    """What a restart leaves: the chats as last written, and a new Console reading them."""
    await console.history._store.async_save({"people": console.history.people})  # noqa: SLF001 (the final write before stopping)
    entry = hass.config_entries.async_entries("console")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data["console"]


async def test_a_question_cut_off_by_a_restart_gets_a_plain_reply_and_a_try_again(hass, console, model, hass_ws_client, hass_admin_user):
    link(console)
    model.say("Done. [[control]]")
    first, _ = await chat(hass, hass_ws_client, "what's on in the kitchen")
    thread = first["thread_id"]
    # The next question was stored, then Home Assistant stopped before the reply.
    console.history.add(hass_admin_user.id, "you", "set the kitchen up for dinner", thread)
    console = await restart(hass, console)

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "console/chat/history", "thread_id": thread})
    page = (await client.receive_json())["result"]
    last = page["messages"][-1]
    assert page["working"] is False
    assert last["who"] == "console" and last["text"] == wording.TURN_INTERRUPTED and last["failed"] is True
    assert last["retry"] == "set the kitchen up for dinner"

    # Try again: the same words, in the same chat, answered as usual.
    model.say("The kitchen is set for dinner. [[control]]")
    link(console)
    _, events = await chat(hass, hass_ws_client, last["retry"], client, thread_id=thread)
    assert events[-1]["reply"] == "The kitchen is set for dinner."
    whos = [m["who"] for m in console.history.page(hass_admin_user.id, thread, limit=50)["messages"]]
    assert whos == ["you", "console", "you", "console", "you", "console"]


async def test_a_chat_that_was_answered_is_left_as_it_was(hass, console):
    history = ChatHistory(hass)
    await history._store.async_save({"people": {"u1": [{"id": "t1", "title": "x", "made": "2026-11-28T10:00:00+00:00", "at": "2026-11-28T10:00:01+00:00",  # noqa: SLF001
                                                        "messages": [{"at": "2026-11-28T10:00:00+00:00", "who": "you", "text": "hi"},
                                                                     {"at": "2026-11-28T10:00:01+00:00", "who": "console", "text": "Hello."}]}]}})
    await history.async_load()
    assert [m["who"] for m in history.people["u1"][0]["messages"]] == ["you", "console"]
    assert history._mend() == 0  # noqa: SLF001


def test_the_card_offers_try_again_and_says_failed_taps_plainly():
    card = (Path(wording.__file__).parent / "www" / "console-chat-card.js").read_text()
    assert "message.retry" in card and "this._send(message.retry, post)" in card
    assert "failed = String(e.message || e)" not in card and "tap_failed" in card
    assert wording.REPORT_CARD["retry"] and wording.REPORT_CARD["tap_failed"]


async def test_a_routine_that_didnt_run_is_said_in_consoles_words(hass, console, monkeypatch):
    from .test_suggestions import CONFIG, _admin, _sunrise

    fake = _sunrise(hass, monkeypatch)
    fake.handle({"op": "suggest", "config": CONFIG}, None)
    await console.suggestions.reconcile()
    sid = console.suggestions.state["items"][0]["id"]
    monkeypatch.setattr(fake, "handle", lambda args, user_id: {"error": "Traceback: KeyError 'automation.x'"} if args.get("op") == "try" else {"routines": []})
    with pytest.raises(S.Refused) as refused:
        await console.suggestions.tap(sid, await _admin(hass))
    assert str(refused.value) == wording.SUGGESTION_DIDNT_RUN
