"""Console's own cards lead to Console's own screens (owner, 2026-12-30): a device's screen, the Add tab, the chat."""

from __future__ import annotations

from pathlib import Path

WWW = Path(__file__).parents[1] / "custom_components/console/www"


def test_the_house_cards_lead_to_consoles_own_screens() -> None:
    cards, chat = (WWW / "console-screens.js").read_text(), (WWW / "console-chat-card.js").read_text()
    # A device opens Console's screen for it, over the list; Add is Console's Add tab; a routine is asked for in the chat.
    assert 'else if (name === "open" && admin) this._open(at.dataset.id, at.dataset.name);' in cards
    assert 'sheet.open({ show: "device", device: id, title: name });' in cards and 'if (name === "add") go(ADD);' in cards
    assert 'const ADD = "/console-home/add", CHAT = "/console-home/home";' in cards and cards.count("go(`${CHAT}?say=") == 2
    assert 'type: "console/screen/mains"' in cards  # and the main control is the one its person chose
    # The chat puts those first words in the box and sends nothing; a screen that came beside a reply opens under it.
    draft = chat[chat.index("  _draft() {"):chat.index("  _build() {")]
    assert 'asked.get("say")' in draft and "this._area.value = text.slice(0, 200)" in draft and "_send(" not in draft
    assert "this._screen(turn, meta.screen, true);" in chat and "this._screen(turn, (message.meta || {}).screen, false);" in chat
    assert 'import "./console-sheet.js"' in chat and 'document.createElement("console-sheet")' in chat  # the same sheet as the Add tab
    assert "if (this._sheet) this._sheet.close();" in chat  # one at a time
    # The welcome is one person's at a time: the card asks the box before it starts, and offers Take over.
    assert 'type: "console/onboarding/hold", ...(take_over ? { take_over: true } : {})' in chat and '[["Take over", () => begin(true)]]' in chat
