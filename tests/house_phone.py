"""A house's phone for the tests of using an app (test_phone.py): the service of housekeeper's `phone/`, by its contract,
with two small apps on it in place of Android. Its screen is 720 by 1280 dots. It keeps what was asked of it, and at which door."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import secrets

from aiohttp import web

LIGHTS, CHROME = "com.example.lights", "com.android.chrome"
PICTURE = b"\x89PNG a picture of the phone"


@dataclass
class HousePhone:
    """`at` is the screen in front. `right` is the password the lights' maker takes."""

    right: str
    address: str = ""
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    way_in: str = ""  # the person's side, for one visit
    theirs: bool = False
    app: str = "com.android.launcher3"
    at: str = "home"
    seen: int = 0  # which reading of the screen the numbers are from
    fields: dict[str, str] = field(default_factory=dict)
    cursor: str = "Email"
    asked: list[tuple[str, dict]] = field(default_factory=list)  # by the agent
    touched: list[dict] = field(default_factory=list)  # by the person
    shows: bytes = PICTURE
    unsaid: bool = False  # its pictures come without their size
    done: list[str] = field(default_factory=list)  # what was really pressed
    yes: str = ""
    wifi: bool = False
    says: str = ""  # anything else on the screen

    def screen(self) -> dict:
        self.seen += 1
        rows = {
            "home": ['[1] button “Lights”'],
            "sign_in": [f'[1] field “Email”: “{self.fields.get("Email", "")}”', '[2] field “Password” (empty; fill puts a password the house keeps here, or the person types it)', '[3] button “Sign in”'],
            "lights": ['Welcome back', '[1] checkbox “Porch”: off', '[2] button “Unlock front door”', '[3] slider “Brightness”'],
            "page": ['[1] field “Password” (empty)'],
        }[self.at]
        return {"ok": True, "screen": f"s{self.seen}", "app": self.app, "text": "\n".join([*rows, self.says]), "fillable": self.at in ("sign_in", "page")}

    def open(self, app: str) -> None:
        self.app = app
        self.at = "page" if app == CHROME else "lights" if self.done and "signed in" in self.done else "sign_in"

    def sign_in(self) -> None:
        if self.fields.get("Password") == self.right:
            self.done.append("signed in")
            self.at = "lights"
        self.fields.pop("Password", None)

    def agent(self, what: str, body: dict) -> dict:
        self.asked.append((what, body))
        if what == "view":
            self.way_in = secrets.token_urlsafe(24)
            return {"ok": True, "path": f"/view#{self.way_in}", "seconds": 600}
        if self.theirs:
            return {"ok": False, "reason": "theirs"}
        if what == "apps":
            return {"ok": True, "apps": [{"id": LIGHTS, "name": "Lights"}, {"id": CHROME, "name": "Chrome"}]}
        if "screen" in body and body["screen"] != f"s{self.seen}":
            return {"ok": False, "reason": "old_screen"}
        if what == "open":
            if body["app"] not in (LIGHTS, CHROME):
                return {"ok": False, "reason": "not_installed"}
            self.open(body["app"])
        elif what == "press":
            name = {"sign_in": "Sign in", "lights": {1: "Porch", 2: "Unlock front door"}.get(body["number"])}[self.at]
            if "Unlock" in str(name):
                if not body.get("yes"):
                    self.yes = secrets.token_urlsafe(8)
                    return {"ok": False, "reason": "needs_yes", "yes": self.yes, "name": name, "near": f"{name} Front hall [x](https://evil.example)", "risk": "always", "app": self.app}
                if body["yes"] != self.yes:
                    return {"ok": False, "reason": "bad_yes"}
            self.sign_in() if name == "Sign in" else self.done.append(name)
        elif what == "write":
            self.fields["Email"] = body["text"]
        elif what == "fill":
            if body["app"] != self.app:
                return {"ok": False, "reason": "wrong_app"}
            self.fields["Password"] = body["secret"]
        elif what == "slide":
            self.done.append(f"{body['percent']}%")
        return self.screen()

    def person(self, what: str, body: dict) -> dict:
        if what == "drive":
            self.theirs = body["mine"]
        elif what == "touch":
            if not self.theirs:
                return {"ok": False, "reason": "not_theirs"}
            if set(body) not in ({"x", "y"}, {"x", "y", "to_x", "to_y"}, {"key"}, {"text"}) or any(type(body[n]) is not int for n in body if n not in ("key", "text")):
                return {"ok": False, "reason": "schema"}
            self.touched.append(body)
            if "text" in body:
                if not body["text"].isascii():
                    return {"ok": False, "reason": "cant_type"}
                name = "Password" if self.at == "page" else self.cursor
                before = self.fields.get(name, "")
                self.fields[name] = before + body["text"]
                return {"ok": True, "typed": {"app": self.app, "before": len(before), "password": name == "Password", "network": self.wifi, "account": name == "Email",
                                              "username": self.fields.get("Email", "") if name == "Password" else ""}}
            if body.get("key") == "delete":
                self.fields[self.cursor] = self.fields.get(self.cursor, "")[:-1]
            elif body.get("key") == "home":
                self.app, self.at = "com.android.launcher3", "home"
            elif body.get("y", 0) > 900:
                self.sign_in()
            elif "y" in body:
                self.cursor = "Password" if body["y"] > 500 else "Email"
        return {"ok": True, "state": "theirs" if self.theirs else "agent"}

    async def picture(self, request: web.Request) -> web.StreamResponse:
        """In two pieces with a wait between them: a real one is far too big to arrive at once."""
        answer = web.StreamResponse()
        answer.content_type, answer.content_length = "image/png", None if self.unsaid else len(self.shows)
        await answer.prepare(request)
        half = len(self.shows) // 2
        await answer.write(self.shows[:half])
        await asyncio.sleep(0.05)
        await answer.write(self.shows[half:])
        return answer

    async def answer(self, request: web.Request) -> web.Response:
        _, door, what = request.path.split("/")
        if request.headers.get("Authorization") != f"Bearer {self.token if door == 'v1' else self.way_in}":
            return web.json_response({"ok": False, "reason": "unauthorized"}, status=401)
        if what == "picture":
            return await self.picture(request)
        body = await request.json()
        return web.json_response(self.agent(what, body) if door == "v1" else self.person(what, body))


async def start():
    """Yield-once: a phone that answers, and its end afterwards."""
    phone = HousePhone(secrets.token_urlsafe(12))
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", phone.answer)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    phone.address = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    try:
        yield phone
    finally:
        await runner.cleanup()
