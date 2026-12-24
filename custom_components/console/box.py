"""How the box itself is doing (owner, 2026-12-23: "one screen in the console settings section that shows me the
box's memory and disk etc... usage ... READONLY"): memory, disk, processor, temperature and how long it's been on.

Read from the system when someone looks, and every five minutes for the last day's lines. Those are kept in
memory only: a restart starts them again, and nothing is written to the disk this page watches. Nothing
here changes anything, and none of it leaves the house."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
import logging
from pathlib import Path
import shutil
import time
from typing import Any

import psutil

from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util.unit_conversion import TemperatureConverter

from . import wording

_LOGGER = logging.getLogger(__name__)
EVERY = timedelta(minutes=5)
KEPT = 24 * 12  # a day
LOOK_S = 0.3  # how long the processor is watched for one reading
# (from here it's worth knowing, from here it needs doing something about)
LIMITS = {"disk": (85, 95), "memory": (88, 96), "temperature": (80, 92), "processor": (90, 101)}
BACKUPS_WORTH = 0.02  # of the disk: from here, old backups are worth naming as something to clear
BUSY_READINGS = 3  # a processor at full for a moment is a processor working; for a quarter of an hour it's news
CHIP = ("cpu", "soc", "core", "k10temp", "acpitz")
ZONES = Path("/sys/class/thermal")
OWN_NETWORK = ("lo", "docker", "veth", "br-", "hassio")  # inside the box, not to and from it
BOARDS = {"Arduino SA,Imola": "Arduino UNO Q"}


def _percent(used: float, total: float) -> float:
    return round(100 * used / total, 1) if total else 0.0


def _gb(size: float) -> str:
    return f"{size / 1e9:.1f} GB"


def _zone(zone: Path) -> float | None:
    try:
        if (zone / "type").read_text().strip().lower().startswith(("cpu", "soc", "core", "x86_pkg")):
            return int((zone / "temp").read_text()) / 1000
    except (OSError, ValueError):
        pass
    return None


def _temperature() -> float | None:
    """The processor's own warmth where it says so, otherwise the warmest thing on the board. Celsius.
    The processor is asked by itself first: asking every sensor includes the Wi-Fi chip's, and on an Arduino UNO Q that
    one never answers and holds up the reading for 5 seconds (measured 2026-12-23)."""
    if zones := [now for zone in ZONES.glob("thermal_zone*") if (now := _zone(zone)) is not None and 0 < now < 130]:
        return round(max(zones), 1)
    try:
        found = psutil.sensors_temperatures()
    except (AttributeError, OSError):  # not every system has them
        return None
    named = [(name.lower(), reading.current) for name, rows in found.items() for reading in rows if reading.current and 0 < reading.current < 130]
    chip = [now for name, now in named if name.startswith(CHIP)]
    return round(max(chip or [now for _, now in named]), 1) if named else None


def _board() -> str | None:
    try:
        name = Path("/proc/device-tree/model").read_text(encoding="utf-8", errors="ignore").strip("\x00 \n")
    except OSError:
        return None
    return BOARDS.get(name, name)[:60] or None


def _size(paths: list[Path]) -> int:
    total = 0
    for path in paths:
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def read(config: str, everything: bool = True) -> dict[str, Any]:
    """The box now. It waits a moment to watch the processor, so never on Home Assistant's own loop."""
    memory, disk, warmth = psutil.virtual_memory(), shutil.disk_usage(config), _temperature()
    used = memory.total - memory.available
    now: dict[str, Any] = {
        "memory": {"percent": _percent(used, memory.total), "used": used, "total": memory.total},
        "disk": {"percent": _percent(disk.used, disk.used + disk.free), "used": disk.used, "total": disk.used + disk.free},
        "processor": {"percent": psutil.cpu_percent(interval=LOOK_S), "cores": psutil.cpu_count() or 1},
        "temperature": None if warmth is None else {"celsius": warmth},
    }
    if not everything:
        return now
    folder, swap, network = Path(config), psutil.swap_memory(), [0, 0]
    for name, moved in psutil.net_io_counters(pernic=True).items():
        if not name.startswith(OWN_NETWORK):
            network = [network[0] + moved.bytes_recv, network[1] + moved.bytes_sent]
    return now | {
        "on_since": int(psutil.boot_time()),
        "home_assistant": {"since": int(psutil.Process().create_time()), "memory": psutil.Process().memory_info().rss},
        "history": _size(list(folder.glob("home-assistant_v2.db*"))),
        "backups": _size(list((folder / "backups").glob("*"))),
        "swap": {"used": swap.used, "total": swap.total},
        "network": {"received": network[0], "sent": network[1]},
        "board": _board(),
    }


class Box:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.day: deque[dict[str, Any]] = deque(maxlen=KEPT)
        self._stop = None

    @callback
    def start(self) -> None:
        self._stop = async_track_time_interval(self.hass, self._keep, EVERY, name="console box")

    @callback
    def stop(self) -> None:
        if self._stop:
            self._stop()
            self._stop = None

    async def _keep(self, _now: datetime | None = None) -> None:
        try:
            now = await self.hass.async_add_executor_job(read, self.hass.config.config_dir, False)
        except Exception:  # noqa: BLE001 (a reading that can't be taken is a gap in a line, nothing more)
            _LOGGER.debug("Console: the box couldn't be read", exc_info=True)
            return
        self.day.append({"at": int(time.time()), **{key: self._number(now, key) for key in ("memory", "processor", "temperature")}})

    def _number(self, now: dict[str, Any], key: str) -> float | None:
        """One reading as it's shown: a percentage, or degrees in this house's own unit."""
        if not (part := now.get(key)):
            return None
        return self._degrees(part["celsius"]) if key == "temperature" else part["percent"]

    def _degrees(self, celsius: float) -> float:
        return round(TemperatureConverter.convert(celsius, UnitOfTemperature.CELSIUS, self.hass.config.units.temperature_unit), 1)

    def _how(self, now: dict[str, Any], key: str) -> str:
        """fine, high or full: from the reading, and for the processor from the last quarter of an hour."""
        if not (part := now.get(key)):
            return "fine"
        value = part["celsius"] if key == "temperature" else part["percent"]
        if key == "processor":
            last = [r["processor"] for r in list(self.day)[-BUSY_READINGS:]]
            value = min([value, *last]) if len(last) == BUSY_READINGS else 0
        high, full = LIMITS[key]
        return "full" if value >= full else "high" if value >= high else "fine"

    async def report(self) -> dict[str, Any]:
        """Everything the page shows."""
        now = await self.hass.async_add_executor_job(read, self.hass.config.config_dir)
        for key in LIMITS:
            if now.get(key):
                now[key]["how"] = how = self._how(now, key)
                now[key]["flag"] = wording.BOX_FLAGS[key].get(how)
        if now["temperature"]:
            now["temperature"] |= {"now": self._number(now, "temperature"), "unit": self.hass.config.units.temperature_unit}
        worst = next((key for level in ("full", "high") for key in LIMITS if (now.get(key) or {}).get("how") == level), None)
        says = wording.BOX_FINE if worst is None else wording.BOX_SAYS[worst][now[worst]["how"]]
        if worst == "disk" and now["backups"] > BACKUPS_WORTH * now["disk"]["total"]:
            says += " " + wording.box_backups(_gb(now["backups"]))
        return {"at": int(time.time()), "now": now, "day": list(self.day), "says": says, "well": worst is None}

    async def facts(self) -> dict[str, Any]:
        """The same in a few words, for when someone asks the chat."""
        report = await self.report()
        now, gb = report["now"], _gb
        said = {
            "in_short": report["says"],
            "memory": f"{now['memory']['percent']:.0f}% used, {gb(now['memory']['used'])} of {gb(now['memory']['total'])}",
            "disk": f"{now['disk']['percent']:.0f}% used, {gb(now['disk']['used'])} of {gb(now['disk']['total'])}",
            "processor": f"{now['processor']['percent']:.0f}% busy",
            "on_since": datetime.fromtimestamp(now["on_since"]).astimezone().isoformat(timespec="minutes"),
            "where": "Console settings > This box, for administrators (read-only)",
        }
        if now["temperature"]:
            said["temperature"] = f"{now['temperature']['now']:.0f}{now['temperature']['unit']}"
        return said
