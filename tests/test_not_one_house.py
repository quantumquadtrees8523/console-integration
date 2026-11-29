"""Console is installed in more than one household, and each installs exactly these files. So what
ships (the integration, its cards and pages, the Claude Code plugin, the README) names no address, box,
router, device or person of the house it was first built in."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KINDS = {".py", ".js", ".json", ".yaml", ".yml", ".md", ".sh"}
FIRST_HOUSE = re.compile(
    r"\b(duggirala|beelink|mynetworksettings|cr1000b?|verizon|fios|chris|kelsey|brad)\b"
    r"|192\.168\.1\.2\d\d|100\.116\.\d+\.\d+"
    r"|office desk lamp|(office|kitchen) ceiling \d|living room light (left|right)"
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


def test_the_check_knows_that_house_from_a_plain_example() -> None:
    for text in ("at 192.168.1.215", "100.116.67.31", "Office Desk Lamp", "Kitchen Ceiling 2", "Living Room Light Left",
                 "a Beelink box", "the CR1000B's page", "mynetworksettings.com", "/opt/console/console-home"):
        assert FIRST_HOUSE.search(text), text
    for text in ("Kitchen light", "the kitchen ceiling light", "192.168.1.1", "10.0.0.215", "~/console-hub.env",
                 "https://console-home.fly.dev", "quantumquadtrees8523/console-integration"):
        assert not FIRST_HOUSE.search(text), text
