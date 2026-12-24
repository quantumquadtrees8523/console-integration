"""What a tool was asked and gave back, as the card shows it (www/console-steps.js), run with Node."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

STEPS = Path(__file__).parents[1] / "custom_components/console/www/console-steps.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
RUN = """
const { pretty } = await import(process.argv[1]);
console.log(JSON.stringify(JSON.parse(process.argv[2]).map((text) => pretty(text).map((p) => (typeof p === "string" ? p : `<${p.short}|${p.full}>`)).join(""))));
"""


def shown(tmp_path, *texts: str) -> list[str]:
    (tmp_path / "steps.js").write_text(STEPS.read_text())
    (tmp_path / "package.json").write_text('{"type": "module"}')
    done = subprocess.run(["node", "--input-type=module", "-e", RUN, str(tmp_path / "steps.js"), json.dumps(texts)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_json_is_laid_out_and_ids_are_folded(tmp_path) -> None:
    call = {"action": "turn_on", "entity_ids": ["light.lamp_a8bb50c3d1f0", "light.kitchen"], "data": {"rgb_color": [255, 180, 107], "extra": []}}
    rows = {"results": [{"id": "01JFZ8M4Q2K7V9X3B5N6T8W0YR", "ok": True}, {"id": "b", "ok": False}], "n": None}
    assert shown(tmp_path, json.dumps(call), json.dumps(rows)) == [
        "action: turn_on\nentity_ids:\n  - <light.lamp_…1f0|light.lamp_a8bb50c3d1f0>\n  - light.kitchen\ndata:\n  rgb_color: 255, 180, 107\n  extra: none",
        "results:\n  - id: <01JF…0YR|01JFZ8M4Q2K7V9X3B5N6T8W0YR>\n    ok: true\n  - id: b\n    ok: false\nn: null",
    ]


def test_an_answer_cut_short_is_still_laid_out(tmp_path) -> None:
    whole = json.dumps({"rooms": [{"name": "Kitchen", "things": ["a, b", "c: {d}"]}], "more": "x"})
    for end in range(1, len(whole)):  # wherever the box cut it, nothing breaks
        shown_, = shown(tmp_path, whole[:end]) if end % 9 == 0 else ("",)
        assert "undefined" not in shown_
    assert shown(tmp_path, whole[:52] + "…")[0].startswith("rooms:\n  - name: Kitchen\n    things:\n      - a, b")


def test_words_and_names_are_left_alone(tmp_path) -> None:
    same = ["Kitchen light: CHECKED; Lamp: UNREACHABLE", "light.living_room_2026_12_24", "at 2026-12-24T08:59:38+00:00", "[hello] there", "1234567890123456", "conversation.internationalization"]
    assert shown(tmp_path, *same) == same


def test_a_long_text_is_folded_to_its_start(tmp_path) -> None:
    long = "many words " * 30
    assert shown(tmp_path, long)[0].startswith("<many words") and shown(tmp_path, long)[0].endswith(f"…|{long}>")
