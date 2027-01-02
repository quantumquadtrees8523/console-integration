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
Object.assign(globalThis, { HTMLElement: class {}, customElements: { define() {}, get() {} }, window: globalThis, document: { createElement: () => ({ setAttribute() {}, addEventListener() {} }) }, AudioBuffer: class {} });
const { Call, Ear } = await import(process.argv[1]);
const loud = new Float32Array(320).fill(0.2), quiet = new Float32Array(320).fill(0.0001);
const ear = new Ear(), events = [];
for (const [n, frame] of [[20, quiet], [40, loud], [20, quiet], [30, loud], [60, quiet]])
  for (let i = 0; i < n; i++) { const what = ear.frame(frame); if (what) events.push(what === "start" || what === "nothing" ? what : what.maybe ? ["maybe", what.maybe.length] : ["said", what.said.length, what.still]); }

// A call with everything around it pretended: what does it send, ask, play and say, and when?
const wait = (ms = 0) => new Promise((r) => setTimeout(r, ms));
const pretend = (hears) => {
  const log = [], open = [];
  const call = Object.create(Call.prototype);
  Object.assign(call, {
    ear: new Ear(), over: false, muted: false, state: "listening", language: "en", jobs: new Set(), line: Promise.resolve(), quietUntil: 0,
    sounds: { done: { chime: "done", duration: 0 }, failed: { chime: "failed", duration: 0 }, asks: { chime: "asks", duration: 0 }, "Done.": { say: "Done." } },
    node: { style: { setProperty() {} } }, $: () => ({ textContent: "", classList: {}, replaceChildren() {} }), edges: { show() {} }, meter: {}, _glow() {}, changed() {}, trouble() {}, _hush() { log.push("hush"); if (this.finish) this.finish(); },
    audio: { destination: {}, createBufferSource: () => ({ connect() {}, start() { log.push(`sound ${this.buffer.chime}`); } }) },
    _load: async (text) => ({ say: text }), _play(sound) { log.push(`say ${sound.say}`); return new Promise((r) => { this.finish = r; if (!this.long) setTimeout(r, 1); }); },
    fetch: async (path, options) => { if (path.endsWith("/hear")) { log.push("heard"); const text = hears.shift(); return { ok: true, json: async () => ({ text, ms: 5 }) }; } log.push("timing"); call.timing = JSON.parse(options.body); return { ok: true }; },
    ask: (text, on) => { log.push(`ask ${text}`); return new Promise((resolve) => open.push({ text, ...on, resolve })); },
    halt: () => { log.push("halt"); for (const one of open.splice(0)) one.resolve("Stopped."); },
  });
  const play = async (parts) => { for (const [n, frame] of parts) for (let i = 0; i < n; i++) { call._frame(frame); if (i % 10 === 0) await wait(); } await wait(20); };
  return { call, log, open, play, say: () => play([[10, quiet], [40, loud], [45, quiet]]) };
};
const out = { events };

{ const { log, play } = pretend(["one", "dropped", "two"]);
  await play([[10, quiet], [40, loud], [45, quiet]]);             // one go: the guess is the answer
  await play([[10, quiet], [40, loud], [20, quiet], [30, loud], [45, quiet]]);   // a pause in the middle: the first guess is dropped
  out.pause = log; }

{ const { call, log, open, say } = pretend(["Lights off"]);   // done: its sound at once, then the word, whatever the reply says
  await say(); open[0].outcome("done"); log.push("|"); await wait(5); open[0].resolve("Done. Kitchen light is off."); await wait(30);
  out.done = log; out.timing = Object.keys(call.timing).sort(); out.after = call.state; }

{ const { log, open, say } = pretend(["Lights off", "And the fan"]);   // the second is asked while the first is still being answered
  await say(); open[0].outcome("failed"); await say();
  open[1].outcome("asks"); open[1].resolve("Which fan?"); await wait(30);
  open[0].resolve("The light isn't answering."); await wait(30); out.beside = log; }

{ const { log, open, say } = pretend(["Lights off", "And the fan", "Stop"]);   // "stop" is for all of them
  await say(); await say(); await say(); await wait(30); out.stop = log; }

{ const { call, log, open, say } = pretend(["Tell me a story", "And the weather"]);   // speaking over a reply ends that one only
  call.long = true; await say(); open[0].resolve("Once upon a time."); await wait(30); await say(); call.long = false;
  open[1].resolve("Sunny."); await wait(30); out.over = log; }

{ const { call, log, open, say } = pretend(["Why is it cold"]);   // an answer that takes a while: a few words first, then the answer
  await say(); open[0].first("Let me check."); await wait(30); log.push(call.state); open[0].resolve("A window is open."); await wait(30);
  out.first = log; out.waited = Object.keys(call.timing).sort(); }

{ const { log, open, say } = pretend(["Why is it cold", "And upstairs"]);   // not once it's known how it went, and not when the answer is here
  await say(); open[0].outcome("asks"); open[0].first("Let me check."); await wait(5); open[0].resolve("Which room?"); await wait(30);
  await say(); open[1].first("Let me check."); open[1].resolve("Warm."); await wait(30); out.late = log; }

{ const { call, log, open, say } = pretend(["Why is it cold"]);   // how it went is known while they're being said: they end first, then its sound
  call.long = true; await say(); open[0].first("Let me check."); await wait(5); open[0].outcome("failed"); open[0].resolve("I couldn't tell."); await wait(5);
  log.push("|"); call.long = false; call.finish(); await wait(30); out.ends = log; }

{ const { call, log, open, say } = pretend(["Why is it cold", "And upstairs"]);   // talking over them ends them and not the request
  call.long = true; await say(); open[0].first("Let me check."); await wait(5); await say(); call.long = false;
  open[1].resolve("Warm."); open[0].resolve("A window is open."); await wait(30); out.through = log; }

{ const { call, log, open, say } = pretend(["Why is it cold", "And upstairs"]);   // never over another reply, and nothing waits for a sound that isn't here
  const load = call._load; let come; await say(); open[0].resolve("A window is open."); await wait(30); await say();
  call._load = (text) => text === "Let me check." ? new Promise((r) => { come = () => r({ say: text }); }) : load(text);
  open[1].first("Let me check."); await wait(5); open[1].resolve("Warm."); await wait(30); come(); await wait(10); out.unheard = log; out.end = call.state; }
console.log(JSON.stringify(out));
process.exit(0);
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> dict:
    tmp_path = tmp_path_factory.mktemp("card")
    for name in ("console-call.js", "console-hearth.js"):  # Node takes them as modules by their folder
        (tmp_path / name).write_text((CARD.parent / name).read_text())
    (tmp_path / "package.json").write_text('{"type": "module"}')
    done = subprocess.run(["node", "--input-type=module", "-e", RUN, str(tmp_path / "console-call.js")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_pause_is_sent_early_and_dropped_when_they_go_on(out) -> None:
    start, first, second, said = out["events"]
    assert start == "start" and first[0] == second[0] == "maybe" and second[1] > first[1]
    assert said[0] == "said" and said[1] > second[1] and said[2] == 40
    assert out["pause"] == ["heard", "ask One", "heard", "heard", "ask Two"]  # never heard again at the end


def test_done_is_a_sound_and_a_word_that_are_here_already(out) -> None:
    assert out["done"] == ["heard", "ask Lights off", "sound done", "|", "say Done.", "timing"]  # the sound doesn't wait for the reply
    assert out["timing"] == ["hear_ms", "quiet_ms", "reply_ms", "say_ms", "sound_ms", "total_ms", "way_ms"] and out["after"] == "listening"


def test_something_else_can_be_asked_meanwhile(out) -> None:
    assert out["beside"] == ["heard", "ask Lights off", "sound failed", "heard", "ask And the fan", "sound asks", "say Which fan?", "timing", "say The light isn't answering.", "timing"]


def test_stop_is_for_everything_and_isnt_asked(out) -> None:
    assert out["stop"][:6] == ["heard", "ask Lights off", "heard", "ask And the fan", "heard", "halt"]
    assert "ask Stop" not in out["stop"]


def test_speaking_over_a_reply_ends_it(out) -> None:
    assert out["over"] == ["heard", "ask Tell me a story", "say Once upon a time.", "timing", "hush", "heard", "ask And the weather", "say Sunny.", "timing"]


def test_a_few_words_come_first_when_the_answer_takes_a_while(out) -> None:
    asked = ["heard", "ask Why is it cold"]
    assert out["first"] == [*asked, "say Let me check.", "thinking", "say A window is open.", "timing"]
    assert "first_words_ms" in out["waited"] and "first_words_ms" not in out["timing"]
    assert out["late"] == [*asked, "sound asks", "say Which room?", "timing", "heard", "ask And upstairs", "say Warm.", "timing"]
    assert out["ends"] == [*asked, "say Let me check.", "|", "sound failed", "say I couldn't tell.", "timing"]
    assert out["through"][:5] == [*asked, "say Let me check.", "hush", "heard"]
    assert {"say Warm.", "say A window is open."} < set(out["through"][5:])  # both are still answered
    assert out["unheard"] == [*asked, "say A window is open.", "timing", "heard", "ask And upstairs", "say Warm.", "timing"] and out["end"] == "listening"


def test_the_sounds_are_there_and_short() -> None:
    import wave

    for name in ("done", "failed", "asks"):
        with wave.open(str(CARD.parent / f"sounds/{name}.wav")) as file:
            assert 0.2 < file.getnframes() / file.getframerate() < 0.7
