"""Several requests at once in one chat (owner, 2026-12-24: "conversation should be able to have overlapping inference
requests").

Someone can speak again while Console is still finding the words for the last thing. The new request doesn't wait for
those words: it gets what they are being written from (what was asked, what the tools did and gave back). Home
Assistant gives each request its own copy of a chat's log and keeps the last one to finish, so without this a request
would neither know about the one beside it nor leave it in the chat's memory. In memory only, and only while it matters.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import time

from homeassistant.components import conversation

MOST = 3  # requests at once in one chat
KEPT_S = 600  # Home Assistant forgets a quiet chat before this

BESIDE = (
    "(From Console, not the person: the request above is being answered separately, at the same time as the next one. "
    "Use what is known so far, but don't do it or answer it again.{doing})"
)


@dataclass
class Request:
    """One request's part of its chat log: from what the person said to the end."""

    log: conversation.ChatLog
    start: int
    done: bool = False
    kept: list[conversation.Content] = field(default_factory=list)

    def so_far(self) -> tuple[list[conversation.Content], list]:
        """What happened, and the calls that have no answer yet: a provider refuses a call without one."""
        contents = self.log.content[self.start :]
        for at, content in enumerate(contents):
            if calls := getattr(content, "tool_calls", None):
                answered = {c.tool_call_id for c in contents[at + 1 :] if isinstance(c, conversation.ToolResultContent)}
                if waiting := [call for call in calls if call.id not in answered]:
                    return contents[:at], waiting
        return contents, []


@dataclass
class Chat:
    base: list[conversation.Content]
    requests: list[Request] = field(default_factory=list)
    at: float = 0.0

    def contents(self) -> list[conversation.Content]:
        out = list(self.base)
        for request in self.requests:
            if request.done:
                out += request.kept
                continue
            known, waiting = request.so_far()
            doing = "".join(f" Under way: {call.tool_name.rsplit('__', 1)[-1]} {json.dumps(call.tool_args, default=str)[:300]}." for call in waiting)
            out += [*known, conversation.UserContent(content=BESIDE.format(doing=doing))]
        return out


class Overlaps:
    def __init__(self) -> None:
        self._chats: dict[str, Chat] = {}

    def join(self, log: conversation.ChatLog) -> bool:
        """Put what the chat's other requests know in front of this one. False: there is nothing Home Assistant missed."""
        now = time.monotonic()
        for name, chat in list(self._chats.items()):
            if now - chat.at > KEPT_S and all(request.done for request in chat.requests):
                del self._chats[name]
        chat = self._chats.get(log.conversation_id)
        if chat is None:
            return False
        log.content[1:-1] = chat.contents()
        return True

    def begin(self, log: conversation.ChatLog) -> Request:
        chat = self._chats.setdefault(log.conversation_id, Chat(log.content[1:-1]))
        request = Request(log, len(log.content) - 1)
        chat.requests.append(request)
        return request

    def end(self, request: Request) -> None:
        request.kept, request.done = request.so_far()[0], True
        name = request.log.conversation_id
        chat = self._chats.get(name)
        if chat is None or request not in chat.requests or not all(r.done for r in chat.requests):
            return
        if len(chat.requests) == 1 and not chat.at:  # it was alone: Home Assistant's own log has all of it
            del self._chats[name]
            return
        self._chats[name] = Chat(chat.contents(), at=time.monotonic())

    def forget(self, name: str | None = None) -> None:
        """A chat was deleted (None: all of them)."""
        if name is None:
            self._chats.clear()
        else:
            self._chats.pop(name, None)
