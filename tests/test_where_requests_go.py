"""Every sentence about where things go is true (CON-77): the cloud agent's requests go from the box to
OpenRouter and DeepSeek's models, with the chat's recent messages and the exposed things; the weekly reply-style
run sends up to 200 of a person's messages; the chats are kept on the box; none of it goes through the relay."""

from __future__ import annotations

from pathlib import Path

from custom_components.console import about, features, tools, wording
from custom_components.console.const import MODEL_FLASH, MODEL_PRO, OPENROUTER_URL

WWW = Path(wording.__file__).parent / "www"


def test_the_words_name_the_provider_the_code_calls():
    assert "openrouter.ai" in OPENROUTER_URL and MODEL_FLASH.startswith("deepseek/") and MODEL_PRO.startswith("deepseek/")
    assert "OpenRouter" in wording.PROVIDER and "DeepSeek" in wording.PROVIDER


def test_each_ai_feature_says_what_it_sends_and_where():
    for feature in features.FEATURES:
        sent = wording.FEATURES[feature.key]["sent"]
        if feature.key in ("agent", "pro", "suggestions", "style"):  # the ones that call the cloud agent by themselves
            assert "OpenRouter" in sent and "DeepSeek" in sent, feature.key
    assert "this chat's recent messages" in wording.FEATURES["agent"]["sent"] and "exposed to Assist" in wording.FEATURES["agent"]["sent"]
    assert f"up to {tools.HISTORY_MAX} of that person's own chat messages" in wording.FEATURES["style"]["sent"]
    assert "What it sends, and where" in (WWW / "console-panel.js").read_text()


async def test_what_youve_asked_no_longer_says_the_chat_never_leaves_the_box(hass, console, hass_ws_client):
    panel = (WWW / "console-panel.js").read_text()
    assert "never leaves the box" not in panel.lower() and "esc(k.chat_kept)" in panel
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "console/knows"})
    kept = (await client.receive_json())["result"]["chat_kept"]
    assert kept == wording.CHAT_KEPT and "kept on this box" in kept and "OpenRouter" in kept and "DeepSeek" in kept


async def test_the_chat_says_it_once_before_a_persons_first_chat(hass, console, hass_ws_client):
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "console/status"})
    words = (await client.receive_json())["result"]["onboarding"]["words"]
    assert words["where"] == wording.CHAT_WHERE and "OpenRouter" in words["where"]
    assert "w.where" in (WWW / "console-chat-card.js").read_text()


async def test_the_agent_tells_the_same_when_asked_what_is_kept(hass, console):
    said = await about.facts(hass)
    kept = said.get("what_is_kept") or next(v for v in said.values() if isinstance(v, dict) and "what_is_kept" in v)["what_is_kept"]
    assert "OpenRouter" in kept and "DeepSeek" in kept and "kept on this box only" not in kept
