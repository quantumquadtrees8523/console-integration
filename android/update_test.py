"""One tap takes the app from version 1 to 2, on a running emulator: the real installer, a real APK, and this
machine in place of GitHub. `python3 update_test.py old.apk new.apk`"""

import functools
import http.server
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

APP = "com.quantumquadtrees.console"


def adb(*args: str) -> str:
    return subprocess.run(["adb", *args], capture_output=True, text=True, timeout=60).stdout


def on_screen(words: str) -> tuple[int, int] | None:
    adb("shell", "uiautomator", "dump", "/sdcard/screen.xml")
    found = re.search(
        rf'text="{words}"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', adb("shell", "cat", "/sdcard/screen.xml")
    )
    if not found:
        return None
    left, top, right, bottom = map(int, found.groups())
    return (left + right) // 2, (top + bottom) // 2


def until(what: str, yes, seconds: int = 60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if answer := yes():
            return answer
        time.sleep(1)
    sys.exit(f"UPDATE: never came: {what}\n{adb('shell', 'cat', '/sdcard/screen.xml')[:3000]}")


def version() -> str:
    found = re.search(r"versionCode=(\d+)", adb("shell", "dumpsys", "package", APP))
    return found[1] if found else ""


old, new = sys.argv[1:]
folder = pathlib.Path(tempfile.mkdtemp())
shutil.copy(new, folder / "console.apk")
(folder / "version.json").write_text(json.dumps({"code": 2, "name": "2"}))
(folder / "index.html").write_text("<title>House</title><body style='font:40px serif'>The house")
serve = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 8378), serve).serve_forever, daemon=True).start()

adb("uninstall", APP)
print(adb("install", old))
assert version() == "1", version()
adb("shell", "appops", "set", APP, "REQUEST_INSTALL_PACKAGES", "allow")  # the person's one-time switch
adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")  # answered before, not over the button
adb("shell", "am", "start", "-n", f"{APP}/.MainActivity")
x, y = until("the Update button", lambda: on_screen("Update"))
pathlib.Path("pictures").mkdir(exist_ok=True)
with open("pictures/6-update.png", "wb") as picture:
    subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=picture, timeout=60, check=True)
adb("shell", "input", "tap", str(x), str(y))
until("version 2, with no more taps", lambda: version() == "2")
print("UPDATE: 1 -> 2 with one tap")

adb("shell", "am", "start", "-n", f"{APP}/.MainActivity")
until("the house", lambda: on_screen("The house"))
assert not on_screen("Update"), "still offered when it's the newest"
print("UPDATE: not offered any more")
