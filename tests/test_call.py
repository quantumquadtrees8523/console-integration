"""When a call hears that somebody has finished (www/console-call.js), run with Node, which the checks have."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

CARD = Path(__file__).parents[1] / "custom_components/console/www/console-call.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")

RUN = """
Object.assign(globalThis, { HTMLElement: class {}, customElements: { define() {}, get() {} }, window: globalThis, document: {}, AudioBuffer: class {} });
const { Call, Ear } = await import(process.argv[1]);
const loud = new Float32Array(320).fill(0.2), quiet = new Float32Array(320).fill(0.0001);
const ear = new Ear(), events = [];
for (const [n, frame] of [[20, quiet], [40, loud], [20, quiet], [30, loud], [60, quiet]])
  for (let i = 0; i < n; i++) { const what = ear.frame(frame); if (what) events.push(what === "start" || what === "nothing" ? what : what.maybe ? ["maybe", what.maybe.length] : ["said", what.said.length, what.still]); }

// A call with everything around it pretended: what does it send, and which answer does it use?
const sent = [], asked = [];
const call = Object.create(Call.prototype);
Object.assign(call, {
  ear: new Ear(), turn: 0, over: false, muted: false, state: "listening", language: "en",
  node: { style: { setProperty() {} } }, _show(state) { this.state = state; }, _listen() { this.state = "listening"; }, $: () => ({}),
  fetch: async (path, options) => { sent.push(options.body.size); const text = `heard ${sent.length}`; return { ok: true, json: async () => ({ text, ms: 5 }) }; },
  ask: async (text) => { asked.push(text); return ""; }, _speak: async (reply, mine, began) => {},
});
const play = async (parts) => { for (const [n, frame] of parts) for (let i = 0; i < n; i++) { call._frame(frame); if (i % 10 === 0) await new Promise((r) => setTimeout(r)); } await new Promise((r) => setTimeout(r, 20)); };
await play([[10, quiet], [40, loud], [45, quiet]]);             // one go: the guess is the answer
await play([[10, quiet], [40, loud], [20, quiet], [30, loud], [45, quiet]]);   // a pause in the middle: the first guess is dropped
console.log(JSON.stringify({ events, sent: sent.length, asked }));
"""


def test_a_pause_is_sent_early_and_dropped_when_they_go_on(tmp_path) -> None:
    for name in ("console-call.js", "console-hearth.js"):  # Node takes them as modules by their folder
        (tmp_path / name).write_text((CARD.parent / name).read_text())
    (tmp_path / "package.json").write_text('{"type": "module"}')
    done = subprocess.run(["node", "--input-type=module", "-e", RUN, str(tmp_path / "console-call.js")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    start, first, second, said = out["events"]
    assert start == "start" and first[0] == second[0] == "maybe" and second[1] > first[1]
    assert said[0] == "said" and said[1] > second[1] and said[2] == 40
    assert out["sent"] == 3  # once for the first, twice for the one with a pause: never again at the end
    assert out["asked"] == ["Heard 1", "Heard 3"]
