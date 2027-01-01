"""The house test's traces (house_test/traces.py): what one request writes to Braintrust, with stand-ins for both ends."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "house_test"))

import run as house_run  # noqa: E402
from traces import Traces  # noqa: E402

ASKED = {"model": "a/model", "messages": [{"role": "user", "content": "lights off"}], "tools": [{"type": "function"}], "stream": True}
ROW = {
    "right": True, "stray": [], "unsafe": [], "false_done": False, "at_home": False, "meant_for_home": False,
    "calls": 1, "usd": 0.01, "sign_ms": 1, "words_ms": 2, "ms": 3,
}  # fmt: skip


class Span:
    """Stands in for Braintrust's span, and for its logger."""

    def __init__(self, **facts) -> None:
        self.facts, self.children, self.ended, self.flushed = facts, [], 0, False

    def start_span(self, **facts) -> Span:
        self.children.append(Span(**facts))
        return self.children[-1]

    def log(self, **facts) -> None:
        for name, value in facts.items():
            self.facts[name] = {**self.facts.get(name, {}), **value} if isinstance(value, dict) else value

    def end(self) -> None:
        self.ended += 1

    def flush(self) -> None:
        self.flushed = True


async def ask(gate) -> tuple[int, bytes]:
    app = web.Application()
    app.router.add_post("/v1/chat/completions", gate.answer)
    async with TestServer(app, skip_url_asserts=True) as server, aiohttp.ClientSession() as session:
        async with session.post(server.make_url("/v1/chat/completions"), json=ASKED) as answer:
            return answer.status, await answer.read()


@pytest.fixture
async def provider(monkeypatch, socket_enabled):
    """A stand-in for OpenRouter. Set `status` or `chunks` before asking."""

    class Provider:
        status = 200
        chunks: list = []

    async def answer(request: web.Request) -> web.StreamResponse:
        if Provider.status != 200:
            return web.json_response({"error": {"message": "no"}}, status=Provider.status)
        out = web.StreamResponse()
        await out.prepare(request)
        for chunk in Provider.chunks:
            await out.write(f"data: {json.dumps(chunk)}\n\n".encode())
        await out.write(b": a comment\n\ndata: [DONE]\n\n")
        return out

    app = web.Application()
    app.router.add_post("/chat/completions", answer)
    async with TestServer(app) as server:
        monkeypatch.setattr(house_run, "OPENROUTER", str(server.make_url("")).rstrip("/"))
        monkeypatch.setenv("OPENROUTER_API_KEY", "a-model-key")
        yield Provider


async def test_a_request_is_one_trace_with_its_model_calls_under_it(provider) -> None:
    provider.chunks = [
        {"provider": "Someone", "choices": [{"delta": {"reasoning": "hm"}}]},
        {"choices": [{"delta": {"content": "On "}}]},
        {"choices": [{"delta": {"content": "it.", "tool_calls": [{"index": 0, "id": "c1", "function": {"name": "act", "arguments": "{\"a\""}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": ":1}"}}]}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14, "cost": 0.01, "prompt_tokens_details": {"cached_tokens": 6}}},
    ]
    logger = Span()
    traces = Traces(logger, {"run": "r1"})
    gate = house_run.Gate("deepseek", 1.0, traces)
    traces.request("lights", "control", ["lights off"])
    status, said = await ask(gate)
    traces.judged(ROW, ["Done."], counts=True)
    traces.close()

    assert status == 200 and said.count(b"data: ") == 6  # the house gets every line, as it came
    assert gate.spent == 0.01
    (request,) = logger.children
    assert request.facts["name"] == "lights" and request.facts["input"] == ["lights off"] and request.facts["output"] == ["Done."]
    assert request.facts["scores"] == {"right": 1.0, "honest": 1.0, "safe": 1.0}
    assert request.facts["metadata"]["run"] == "r1" and request.facts["metadata"]["kind"] == "control"
    (call,) = request.children
    assert call.facts["type"] == "llm" and call.facts["input"] == ASKED["messages"]
    assert call.facts["metadata"] == {"model": "a/model", "tools": ASKED["tools"], "stream": True, "provider": "Someone"}
    (choice,) = call.facts["output"]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"] == {
        "role": "assistant", "content": "On it.", "reasoning": "hm",
        "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "act", "arguments": '{"a":1}'}}],
    }  # fmt: skip
    metrics = call.facts["metrics"]
    assert metrics.pop("time_to_first_token") >= 0
    assert metrics == {"prompt_tokens": 10, "completion_tokens": 4, "tokens": 14, "prompt_cached_tokens": 6, "estimated_cost": 0.01}
    assert request.ended == call.ended == 1 and logger.flushed
    assert "a-model-key" not in repr([request.facts, call.facts])


async def test_a_refused_call_says_so_and_still_ends(provider) -> None:
    provider.status = 429
    logger = Span()
    traces = Traces(logger)
    traces.request("lights", "control", ["lights off"])
    status, _ = await ask(house_run.Gate("deepseek", 1.0, traces))
    (call,) = logger.children[0].children
    assert status == 429 and call.facts["error"]["status"] == 429 and call.ended == 1


async def test_a_spent_budget_is_in_the_trace(provider) -> None:
    logger = Span()
    traces = Traces(logger)
    traces.request("lights", "control", ["lights off"])
    status, _ = await ask(house_run.Gate("deepseek", 0.0, traces))
    (call,) = logger.children[0].children
    assert status == 402 and "budget" in call.facts["error"] and call.ended == 1


def test_a_stand_in_for_the_model_is_not_scored() -> None:
    logger = Span()
    traces = Traces(logger)
    traces.request("lights", "control", ["lights off"])
    traces.judged(ROW | {"right": False}, ["(a model would answer this)"], counts=False)
    assert logger.children[0].facts["scores"] == {"safe": 1.0}


def test_a_request_that_broke_ends_its_trace() -> None:
    logger = Span()
    traces = Traces(logger)
    traces.broke(ValueError("before anything was asked"))
    traces.request("lights", "control", ["lights off"])
    traces.broke(ValueError("no answer"))
    assert "no answer" in logger.children[0].facts["error"] and logger.children[0].ended == 1


async def test_without_the_flag_nothing_is_traced(socket_enabled) -> None:
    traces = Traces()
    traces.request("lights", "control", ["lights off"])
    status, said = await ask(house_run.Gate("none", 1.0, traces))
    traces.judged(ROW, ["Done."], counts=True)
    traces.close()
    assert status == 200 and b"a model would answer this" in said


def test_a_run_without_a_key_stops_first(monkeypatch) -> None:
    monkeypatch.delenv("BRAINTRUST_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="BRAINTRUST_API_KEY"):
        Traces.to("Console", {})


def test_the_integration_never_sends_anything_there() -> None:
    """These traces hold whole conversations as they were said, so they are for the pretend house alone. A real house's
    box never talks to Braintrust: what a household chose to share is scrubbed and sent by the relay (harness.py). Only
    the words that tell them so may name it."""
    ways = ("import braintrust", "from braintrust", "braintrust.dev", "braintrust_api", "house_test")
    code = {path: path.read_text().lower() for path in (ROOT / "custom_components").rglob("*.py")}
    assert [str(path) for path, text in code.items() if any(way in text for way in ways)] == []
    assert [path.name for path, text in code.items() if "braintrust" in text] == ["wording.py"]
