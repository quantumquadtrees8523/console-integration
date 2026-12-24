"""The box's own page: memory, disk, processor and temperature, to look at and never to change."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.console import about, box, wording
from custom_components.console.const import DOMAIN

GB = 1_000_000_000


def reading(memory=40.0, disk=50.0, processor=5.0, celsius=37.5):
    return {
        "memory": {"percent": memory, "used": 2 * GB, "total": 4 * GB},
        "disk": {"percent": disk, "used": 9 * GB, "total": 18 * GB},
        "processor": {"percent": processor, "cores": 4},
        "temperature": None if celsius is None else {"celsius": celsius},
        "on_since": 1_700_000_000, "home_assistant": {"since": 1_700_000_100, "memory": 500_000_000},
        "history": 700_000, "backups": 10_000_000, "swap": {"used": 0, "total": 2 * GB},
        "network": {"received": 1, "sent": 2}, "board": "Arduino UNO Q",
    }


@pytest.fixture
def says(monkeypatch):
    now = reading()
    monkeypatch.setattr(box, "read", lambda _config, _everything=True: {k: dict(v) if isinstance(v, dict) else v for k, v in now.items()})
    return now


async def ask(hass, hass_ws_client, token=None):
    client = await (hass_ws_client(hass, token) if token else hass_ws_client(hass))
    await client.send_json_auto_id({"type": "console/box"})
    return await client.receive_json()


async def test_it_reads_this_machine_for_real(hass, console) -> None:
    now = await hass.async_add_executor_job(box.read, hass.config.config_dir)
    for key in ("memory", "disk"):
        assert 0 < now[key]["used"] <= now[key]["total"] and 0 <= now[key]["percent"] <= 100
    assert 0 <= now["processor"]["percent"] <= 100 and now["processor"]["cores"] >= 1
    assert now["on_since"] > 0 and now["home_assistant"]["memory"] > 0


async def test_an_administrator_sees_it_and_a_member_does_not(hass, console, hass_ws_client, hass_read_only_access_token, says) -> None:
    got = (await ask(hass, hass_ws_client))["result"]
    assert got["says"] == wording.BOX_FINE and got["well"] is True
    assert got["now"]["memory"] == {"percent": 40.0, "used": 2 * GB, "total": 4 * GB, "how": "fine", "flag": None}
    refused = await ask(hass, hass_ws_client, hass_read_only_access_token)
    assert refused["success"] is False and refused["error"]["code"] == "unauthorized"


@pytest.mark.parametrize(
    ("part", "value", "how"),
    [("disk", 86, "high"), ("disk", 96, "full"), ("memory", 97, "full"), ("celsius", 82, "high"), ("celsius", 95, "full")],
)
async def test_it_says_what_is_wrong_and_what_to_do(hass, console, says, part, value, how) -> None:
    says.update(reading(**{part: float(value)}))
    got = await hass.data[DOMAIN].box.report()
    key = "temperature" if part == "celsius" else part
    assert got["well"] is False and got["now"][key]["how"] == how and got["says"] == wording.BOX_SAYS[key][how]
    assert got["now"][key]["flag"] == wording.BOX_FLAGS[key][how]


async def test_old_backups_are_named_only_when_they_take_up_room(hass, console, says) -> None:
    says.update(reading(disk=90.0) | {"backups": 3 * GB})
    assert (await hass.data[DOMAIN].box.report())["says"].endswith(wording.box_backups("3.0 GB"))


async def test_a_busy_moment_is_not_news_but_a_quarter_of_an_hour_is(hass, console, says) -> None:
    mine = hass.data[DOMAIN].box
    says.update(reading(processor=99.0))
    assert (await mine.report())["well"] is True
    for _ in range(box.BUSY_READINGS):
        await mine._keep()
    assert (await mine.report())["says"] == wording.BOX_SAYS["processor"]["high"]


async def test_the_last_day_is_kept_in_memory_only_and_never_grows(hass, console, says, hass_storage) -> None:
    mine = hass.data[DOMAIN].box
    for _ in range(box.KEPT + 5):
        await mine._keep()
    report = await mine.report()
    assert len(report["day"]) == box.KEPT and set(report["day"][0]) == {"at", "memory", "processor", "temperature"}
    assert "box" not in hass.data[DOMAIN].data and "day" not in hass.data[DOMAIN].data


async def test_a_box_that_cannot_say_its_temperature_still_has_a_page(hass, console, says) -> None:
    says.update(reading(celsius=None))
    mine = hass.data[DOMAIN].box
    await mine._keep()
    report = await mine.report()
    assert report["now"]["temperature"] is None and report["well"] is True and report["day"][0]["temperature"] is None
    assert "temperature" not in await mine.facts()


async def test_the_chat_can_answer_the_same(hass, console, says) -> None:
    said = (await about.facts(hass))["this_box"]
    assert said["memory"] == "40% used, 2.0 GB of 4.0 GB" and said["in_short"] == wording.BOX_FINE


def test_the_processors_own_sensors_are_read_and_no_others(monkeypatch, tmp_path) -> None:
    """One sensor that never answers (the Wi-Fi chip's, on an Arduino UNO Q) held up every reading for 5 seconds."""
    for name, kind, warmth in (("thermal_zone0", "wlan-thermal", "70000"), ("thermal_zone1", "cpuss0-thermal", "41500"), ("thermal_zone2", "cpuss1-thermal", "broken")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "type").write_text(kind + "\n")
        (tmp_path / name / "temp").write_text(warmth + "\n")
    monkeypatch.setattr(box, "ZONES", tmp_path)
    monkeypatch.setattr(box.psutil, "sensors_temperatures", lambda: pytest.fail("every sensor was asked"), raising=False)
    assert box._temperature() == 41.5


def test_the_processor_is_believed_over_the_rest_of_the_board(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(box, "ZONES", tmp_path)  # a machine that says it another way
    row = lambda now: [SimpleNamespace(current=now)]  # noqa: E731
    monkeypatch.setattr(box.psutil, "sensors_temperatures", lambda: {"cpuss0_thermal": row(41.0), "camera_thermal": row(60.0)}, raising=False)
    assert box._temperature() == 41.0
    monkeypatch.setattr(box.psutil, "sensors_temperatures", lambda: {"camera_thermal": row(60.0)}, raising=False)
    assert box._temperature() == 60.0
    monkeypatch.setattr(box.psutil, "sensors_temperatures", dict, raising=False)
    assert box._temperature() is None
