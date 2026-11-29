"""Console's own reads of the house aren't another agent's requests (CON-56). The chat card's suggestions read how
the house is used through Sunrise's `usage` tool, at most hourly while a card is open; those calls used to show on
the Plan tab, and in usage details, as requests by "Claude and other agents". These tests load the real Sunrise
(SUNRISE_REPO, or ../sunrise), which records every tool call the way Console reads them."""

from __future__ import annotations

import time

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import loader
from homeassistant.core import Context
from homeassistant.helpers import llm

from custom_components.console.const import PATH_CLAUDE

from .test_metrics import _sunrise


@pytest.fixture
async def sunrise(hass, console, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(_sunrise()))  # custom_components is a namespace package: Sunrise's folder joins Console's
    hass.data.pop(loader.DATA_CUSTOM_COMPONENTS, None)
    hass.config.config_dir = str(tmp_path)
    entry = MockConfigEntry(domain="sunrise", title="Sunrise", unique_id="sunrise")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    console.guard.apply()
    return entry


async def claude(hass, tool: str, args: dict | None = None) -> None:
    """Another agent (Claude through Home Assistant's MCP server) calling one of Sunrise's tools."""
    owner = await hass.auth.async_create_user("Chris", group_ids=["system-admin"])
    ctx = llm.LLMContext(platform="mcp_server", context=Context(user_id=owner.id), language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sunrise", ctx)
    await api.async_call_tool(llm.ToolInput(tool_name=tool, tool_args=args or {}))


async def test_the_chat_cards_suggestions_reading_the_house_add_nothing(hass, console, sunrise):
    listing = await console.suggestions.listing(admin=True)
    await console.suggestions._usage_task  # noqa: SLF001 (the hourly read, as an open card starts it)
    assert listing["suggested"] is not None
    assert [c["tool"] for c in sunrise.runtime_data.calls] == ["usage"], "the read really went through Sunrise"
    assert console.others.scan(time.time() + 600) == 0
    month = console.summary()
    assert month["by_route"]["other_agent"] == 0 and month["by_agent"].get("other_agents", 0) == 0
    assert console.paths().get(PATH_CLAUDE, {}).get("turns", 0) == 0


async def test_another_agent_at_the_same_moment_still_counts(hass, console, sunrise):
    """Console's mark covers its own tool only: Claude's house_map in the same second is Claude's."""
    started = time.time()
    await console.suggestions._read_usage()  # noqa: SLF001
    await claude(hass, "house_map")
    assert [c["tool"] for c in sunrise.runtime_data.calls] == ["usage", "house_map"]
    assert sunrise.runtime_data.calls[1]["ts"] - started < 5
    assert console.others.scan(time.time() + 600) == 1
    assert console.summary()["by_agent"] == {"other_agents": 1}
    assert console.paths()[PATH_CLAUDE]["turns"] == 1
