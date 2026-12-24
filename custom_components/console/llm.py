"""What Console adds to Sunrise's tools, for every agent that uses them (Claude too): how long things take."""

from __future__ import annotations

from typing import Any

import probatio as vol

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import llm

from .const import DOMAIN, LLM_API_SUNRISE


class TimingsTool(llm.Tool):
    integration = DOMAIN
    name = "console__timings"
    title = "How long Console takes"
    description = (
        "How long agent interactions take in this house, step by step: chat and voice turns, each model call (with its "
        "provider, first word and tokens), tools, hearing and speaking, and other agents' tool calls. Typical (median), "
        "slow (p90) and worst, in milliseconds, plus the newest ones. Numbers only, never what was said. Read it "
        "before answering why Console is slow."
    )
    parameters = vol.Schema(
        {
            vol.Optional("days", description="how far back, 7 unless given"): vol.Coerce(int),
            vol.Optional("recent", description="how many of the newest to list one by one, 10 unless given, at most 100"): vol.Coerce(int),
        }
    )
    annotations = llm.ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        from . import tools, wording  # noqa: PLC0415

        if not await tools._admin(hass, llm_context):  # noqa: SLF001
            return llm.ToolResult(data={"error": wording.TIMINGS_ADMIN}, error=False)
        args: dict[str, Any] = dict(tool_input.tool_args or {})
        report = hass.data[DOMAIN].timings.report(int(args.get("days") or 7), int(args.get("recent", 10)))
        return llm.ToolResult(data=report, error=False)


@callback
def async_get_tools(hass: HomeAssistant, llm_context: llm.LLMContext, api_id: str):
    from homeassistant.components.llm import LLMTools  # noqa: PLC0415

    if api_id != LLM_API_SUNRISE or DOMAIN not in hass.data:
        return None
    return LLMTools(tools=[TimingsTool()])
