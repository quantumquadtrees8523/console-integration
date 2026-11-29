"""Console is installed in more than one household, and each installs exactly these files. So what
ships (the integration, its cards and pages, the Claude Code plugin, the README) holds no address on one
household's own network and no path from the box it was first built on."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KINDS = {".py", ".js", ".json", ".yaml", ".yml", ".md", ".sh"}
# An address on someone's own network or tailnet (the router's usual 192.168.1.1 is fine in an example), or a
# path from the first box. People's names, makers and device names aren't listed here: this file is public too.
FIRST_HOUSE = re.compile(
    r"\b192\.168\.(?!1\.1\b)\d{1,3}\.\d{1,3}\b(?!/)|\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"
    r"|/opt/console|console-hub-src|~/projects",
    re.IGNORECASE,
)


def shipped() -> list[Path]:
    folders = (ROOT / "custom_components" / "console", ROOT / "claude-plugins", ROOT / ".claude-plugin")
    return [ROOT / "README.md", *sorted(p for folder in folders for p in folder.rglob("*") if p.suffix in KINDS)]


def test_nothing_that_ships_names_the_first_house() -> None:
    files = shipped()
    assert len(files) > 40
    for path in files:
        found = FIRST_HOUSE.search(path.read_text(encoding="utf-8"))
        assert not found, (str(path.relative_to(ROOT)), found.group(0))


def test_the_check_knows_an_address_or_a_path_of_one_house_from_a_plain_example() -> None:
    for text in ("at 192.168.4.250", "100.101.1.2", "/opt/console/console-home", "~/projects/console"):
        assert FIRST_HOUSE.search(text), text
    for text in ("Kitchen light", "192.168.1.1", "10.0.0.215", "127.0.0.1", "~/console-hub.env",
                 "https://console-home.fly.dev", "quantumquadtrees8523/console-integration", "version 100.2.3"):
        assert not FIRST_HOUSE.search(text), text
