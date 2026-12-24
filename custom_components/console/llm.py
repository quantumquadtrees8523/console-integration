"""What Console adds to Sunrise's tools, for every agent that uses them (Claude too): how long things take, and
setting something new up."""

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


class ConnectTool(llm.Tool):
    """Console's own chat has this one under its own name (tools.py), and reads a yes in the person's words itself."""

    integration = DOMAIN
    name = "console__connect"
    title = "Connect something to the house"
    description = (
        "Set something up in the house by name: a service, an account, a brand of device (\"Ring\", \"my Hue lights\"). Console "
        "does the setup itself, downloading what it needs, and says when a person is needed. status=done: `says` is what it "
        "brought. status=needs_person: `needs` is what for; give them `link`, which opens exactly there. status=ask_first: "
        "Home Assistant doesn't come with it, but there's an add-on: tell the person everything `ask` says and wait; only after "
        "they say yes to it, call again with the same what and confirmed=true. status=working: it goes on by itself; ask "
        "again in a minute. ok=false: `why` says why. Never ask for a password, code or key: those are typed at `link`."
    )
    parameters = vol.Schema(
        {
            vol.Required("what", description="what to connect, by name"): str,
            vol.Optional("confirmed", description="the person said yes to the add-on this tool just told you about"): bool,
        }
    )
    annotations = llm.ToolAnnotations(read_only=False, destructive=False, idempotent=True, open_world=True)

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> llm.ToolResult:
        from . import connect, tools, wording  # noqa: PLC0415

        if not await tools._admin(hass, llm_context):  # noqa: SLF001
            return llm.ToolResult(data={"error": wording.SETTINGS_ADMIN}, error=False)
        args, context = dict(tool_input.tool_args or {}), llm_context.context
        came = await connect.start(hass, str(args.get("what") or ""), context.user_id if context else None, agent=True, confirmed=args.get("confirmed") is True)
        return llm.ToolResult(data=came, error=False)


@callback
def async_get_tools(hass: HomeAssistant, llm_context: llm.LLMContext, api_id: str):
    from homeassistant.components.llm import LLMTools  # noqa: PLC0415

    if api_id != LLM_API_SUNRISE or DOMAIN not in hass.data:
        return None
    return LLMTools(tools=[TimingsTool()] if llm_context.platform == DOMAIN else [TimingsTool(), ConnectTool()])
