"""The version is written twice, and a release needs both to say the same (0.26.0 was never published: they didn't)."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.console import const


def test_the_manifest_and_const_say_the_same_version():
    manifest = json.loads((Path(const.__file__).parent / "manifest.json").read_text())
    assert manifest["version"] == const.VERSION
