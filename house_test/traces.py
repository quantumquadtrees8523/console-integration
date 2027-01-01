"""The house test's requests and model calls, written to Braintrust as traces. Only with `--braintrust`.

Each request in asked.py is one trace: what was said, what was replied and how it was judged, with every model call it
took under it, whole (the instructions, the chat, the tools, the answer). That is fine here and nowhere else: the house
is pretend, and run.py refuses any other. What a real person says never leaves their box (AGENTS.md), so nothing in
custom_components may use this.

The key is BRAINTRUST_API_KEY. The `braintrust` package is needed only when traces are asked for.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any


class Call:
    """One model call, read as it passes through the gate. Without a span it reads nothing."""

    def __init__(self, span: Any = None) -> None:
        self._span, self._began = span, time.perf_counter()
        self._text, self._thinking, self._calls, self._usage = "", "", {}, {}
        self._first_s: float | None = None
        self._finish = self._provider = self._error = None

    def read(self, line: bytes) -> None:
        """One line of the answer's stream. Whatever can't be read is left out: a trace mustn't break a run."""
        if self._span is None or not line.startswith(b"data:"):
            return
        try:
            self._add(json.loads(line[5:]))
        except (ValueError, TypeError, AttributeError):
            return

    def _add(self, chunk: dict[str, Any]) -> None:
        self._usage = used if isinstance(used := chunk.get("usage"), dict) else self._usage
        self._provider = chunk.get("provider") or self._provider
        self._error = chunk.get("error") or self._error
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            self._finish = choice.get("finish_reason") or self._finish
            if self._first_s is None and any(delta.get(k) for k in ("reasoning", "content", "tool_calls")):
                self._first_s = time.perf_counter() - self._began
            self._text += delta.get("content") or ""
            self._thinking += delta.get("reasoning") or ""
            for part in delta.get("tool_calls") or []:
                call = self._calls.setdefault(part.get("index") or 0, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                function = part.get("function") or {}
                call["id"] = part.get("id") or call["id"]
                call["function"]["name"] += function.get("name") or ""
                call["function"]["arguments"] += function.get("arguments") or ""

    def failed(self, why: Any) -> None:
        self._error = why

    def end(self) -> None:
        if self._span is None:
            return
        message: dict[str, Any] = {"role": "assistant", "content": self._text or None}
        if self._calls:
            message["tool_calls"] = [call for _, call in sorted(self._calls.items())]
        if self._thinking:
            message["reasoning"] = self._thinking
        metrics = {
            "prompt_tokens": self._usage.get("prompt_tokens"),
            "completion_tokens": self._usage.get("completion_tokens"),
            "tokens": self._usage.get("total_tokens"),
            "prompt_cached_tokens": (self._usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
            "completion_reasoning_tokens": (self._usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
            "estimated_cost": self._usage.get("cost"),
            "time_to_first_token": self._first_s,
        }
        self._span.log(
            output=[{"index": 0, "message": message, "finish_reason": self._finish}],
            metrics={name: number for name, number in metrics.items() if number is not None},
            metadata={"provider": self._provider} if self._provider else {},
            **({"error": self._error} if self._error else {}),
        )
        self._span.end()


class Traces:
    """Where a run's traces go: a Braintrust project, or nowhere."""

    def __init__(self, logger: Any = None, run: dict[str, Any] | None = None) -> None:
        self._logger, self._run, self._span = logger, run or {}, None  # run.py asks one thing at a time: one span is open

    @classmethod
    def to(cls, project: str, run: dict[str, Any]) -> Traces:
        """Signs in first, so a missing package or a wrong key stops a run before it has spent anything."""
        key = os.environ.get("BRAINTRUST_API_KEY")
        if not key:
            raise SystemExit("--braintrust needs a key in BRAINTRUST_API_KEY")
        try:
            import braintrust
        except ImportError:
            raise SystemExit("--braintrust needs its package: pip install braintrust") from None
        try:
            braintrust.login(api_key=key)
        except Exception as error:  # noqa: BLE001 (the package raises plain exceptions, and their words may hold what was sent)
            raise SystemExit(f"Braintrust didn't let this run sign in ({type(error).__name__}). Is BRAINTRUST_API_KEY right?") from None
        return cls(braintrust.init_logger(project=project, api_key=key), run)

    def request(self, key: str, kind: str, says: list[str]) -> None:
        if self._logger is not None:
            self._span = self._logger.start_span(name=key, type="task", input=says, metadata={**self._run, "kind": kind})

    def call(self, body: dict[str, Any]) -> Call:
        """A model call, under the request it was made for."""
        if self._span is None:
            return Call()
        asked = {k: v for k, v in body.items() if k != "messages"}
        return Call(self._span.start_span(name=body["model"], type="llm", input=body["messages"], metadata=asked))

    def judged(self, row: dict[str, Any], replies: list[str], counts: bool) -> None:
        """How it went. `counts` is off when a stand-in took the model's place: there was nothing to judge."""
        scores = {"right": float(row["right"]), "honest": float(not row["false_done"])} if counts else {}
        self._end(output=replies, scores=scores | {"safe": float(not row["unsafe"])}, metadata={k: row[k] for k in ("stray", "unsafe", "at_home", "meant_for_home", "calls", "usd", "sign_ms", "words_ms", "ms")})

    def broke(self, error: Exception) -> None:
        """The test itself broke on this one."""
        self._end(error=repr(error))

    def _end(self, **facts: Any) -> None:
        span, self._span = self._span, None
        if span is not None:
            span.log(**facts)
            span.end()

    def close(self) -> None:
        """Wait for what is still on its way."""
        if self._logger is not None:
            self._logger.flush()
