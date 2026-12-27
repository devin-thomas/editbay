"""Script to narration: what is spoken, what is reused, what is kept (tools/voiceover.py)."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voice_fixture import Voice, read_json, tool, write_json  # noqa: E402

import soundfile as sf  # noqa: E402
import voiceover  # noqa: E402
from fake_voice_worker import buzz  # noqa: E402
from ffpin import FFPROBE  # noqa: E402

CUES = """---
title: not spoken
---
# Heading

[B01] The narrator says this. **[VISUAL: two games side by side.
Panel 1 shows the first.
Panel 2 shows [the second].]**

[VISUAL: bare cue]

**NARRATION:** Real line here.
[SFX whoosh]
It continues here.

~~~cue
Never spoken.
~~~

```python
print("never spoken")
```

[B02] It uses C++ ... yes. iPhone sales rose. "Really?" he said. See Dr. Smith.
On-screen: 40%
"""


class Script(unittest.TestCase):
    def parse(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "script.md"
            path.write_text(text, encoding="utf-8")
            return voiceover.parse_script(str(path))

    def test_cues_are_filed_and_never_spoken(self):
        paragraphs, notes = self.parse(CUES)
        self.assertEqual(paragraphs, [
            ("B01", ["The narrator says this."]), (None, ["Real line here.", "It continues here."]),
            ("B02", ["It uses C++ ... yes.", "iPhone sales rose.", '"Really?" he said.', "See Dr. Smith."])])
        filed = "\n".join(notes)
        for cue in ("Panel 1 shows", "[the second]", "bare cue", "whoosh", "Never spoken.", "On-screen: 40%", 'print("never spoken")'):
            self.assertIn(cue, filed)

    def test_a_stray_bracket_stops_the_run_with_its_line(self):
        for bad in ("[VISUAL: never closed", "It has a] bracket.", "One | two."):
            with self.subTest(bad=bad), self.assertRaises(SystemExit) as stop:
                self.parse(f"A good line.\n\n{bad}\n")
            self.assertIn("script.md:3:", str(stop.exception))
            self.assertIn("[VISUAL: ...]", str(stop.exception))
        self.assertEqual(self.parse("Never **ever** read [the docs](https://x.y) twice.")[0][0][1], ["Never **ever** read [the docs](https://x.y) twice."])


class Narration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.voice = Voice(tmp.name).ready()
        self.out = self.voice.dir / "narration"

    def say(self, script, *args):
        path = self.voice.dir / "script.md"
        path.write_text(script, encoding="utf-8")
        done = tool("voiceover.py", path, "--out", self.out, "--config", self.voice.config, *args)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def sentences(self):
        return read_json(self.out / "narration.json")["sentences"]

    def test_a_local_voice_narrates_without_ssh(self):
        real, started = subprocess.run, []
        with mock.patch("subprocess.run", side_effect=lambda cmd, *a, **k: (started.append(cmd[0]), real(cmd, *a, **k))[1]):
            self.say("[B01] It cost $200 in 1991. Two sentences here.\n\n[B02] Another beat.")
        self.assertFalse([c for c in started if Path(c).stem in ("ssh", "scp")], started)
        first, second, third = self.sentences()
        self.assertEqual((first["text"], first["spoken"]), ("It cost $200 in 1991.", "It cost two hundred dollars in nineteen ninety-one."))
        self.assertEqual(first["seed"], second["seed"])
        self.assertNotEqual(first["seed"], third["seed"])
        self.assertAlmostEqual(second["start"] - first["end"], 0.4, delta=0.002)
        self.assertAlmostEqual(third["start"] - second["end"], 0.8, delta=0.002)
        self.assertEqual(sf.info(self.out / "narration.wav").samplerate, 48000)
        take = read_json(self.out / first["file"].replace(".wav", ".json"))
        self.assertEqual((take["identity"]["reference_id"], take["identity"]["model_revision"], take["device"]), ("ref-short", self.voice.ckpt.name, "fake"))

    def test_only_what_changed_is_said_again(self):
        script = "[B01] One line. Two line.\n\n[B02] Three line."
        self.assertIn("(3 generated)", self.say(script))
        self.assertIn("(0 generated)", self.say(script))
        self.assertIn("(1 generated)", self.say("[B01] A new first line. One line. Two line.\n\n[B02] Three line."))
        self.voice.write_config(settings={"non_streaming_mode": True})
        self.assertIn("(3 generated)", self.say(script))
        done = tool("voice_profile.py", "approve", "creator-voice", "--reference", "ref-long", "--why", "closer", "--config", self.voice.config)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("(3 generated)", self.say(script))
        self.assertIn("(3 generated)", self.say(script, "--seed", "8"))

    def test_a_redo_adds_a_take_and_the_third_one_asks_for_a_rewrite(self):
        script = "One fine line, and it has two halves."
        self.say(script)
        kept = (self.out / self.sentences()[0]["file"]).read_bytes()
        self.assertNotIn("rewrite", self.say(script, "--redo", "1"))
        self.assertEqual(self.sentences()[0]["take"], 2)
        self.assertEqual((self.out / self.sentences()[0]["file"].replace("02.wav", "01.wav")).read_bytes(), kept)
        third = self.say(script, "--redo", "1")
        self.assertIn("has 3 takes", third)
        self.assertIn("split it: One fine line. It has two halves.", third)

    def test_a_selected_take_is_used_until_a_newer_one_exists(self):
        script = "Just one line here."
        self.say(script)
        self.say(script, "--redo", "1")
        line = self.sentences()[0]
        write_json(self.out / "selection.json", {line["id"]: {"take": 1, "candidates": [{"take": 1}, {"take": 2}]}})
        self.say(script)
        self.assertEqual(self.sentences()[0]["take"], 1)
        self.say(script, "--redo", "1")
        self.assertEqual(self.sentences()[0]["take"], 3)

    def test_a_quiet_sentence_is_brought_to_the_others(self):
        self.say("The first is plain. The second is QUIET now. The third is plain.")
        gains = [s.get("gain_db", 0) for s in self.sentences()]
        self.assertAlmostEqual(gains[1], 6, delta=0.5)
        self.assertEqual((gains[0], gains[2]), (0, 0))

    def test_a_failed_sentence_keeps_the_others(self):
        path = self.voice.dir / "script.md"
        path.write_text("This is fine. This will FAIL today.", encoding="utf-8")
        done = tool("voiceover.py", path, "--out", self.out, "--config", self.voice.config)
        self.assertEqual(done.returncode, 1)
        self.assertIn("sentence(s) 2 failed", done.stderr)
        self.assertIn("(1 generated)", self.say("This is fine. This will work today."))

    def test_a_draft_voice_in_the_config_needs_no_worker(self):
        config = read_json(self.voice.config)
        config["tts"].update(default_voice="stock", voices={"stock": {"engine": "hyperframes", "voice": "af_heart"}})
        write_json(self.voice.config, config)
        asked = []

        def kokoro(text, voice, out):
            asked.append((text, voice))
            sf.write(out, buzz(1.0), 24000)

        with mock.patch("voiceover.hf_engine", kokoro):
            self.say("It costs $5.")
        self.assertEqual(asked, [("It costs five dollars.", "af_heart")])
        self.assertEqual(tool("voice_profile.py", "check", "stock", "--config", self.voice.config).returncode, 0)

    def test_a_dry_run_needs_no_voice(self):
        """A new user has no config: the spoken lines still print; speaking then names the draft voice."""
        self.voice.config.write_text("{}", encoding="utf-8")
        shown = self.say("It costs $5.", "--dry-run")
        self.assertIn("[001] generate It costs five dollars.", shown)
        self.assertIn("1 of 1 sentences to generate, in the voice you choose next", shown)
        done = tool("voiceover.py", self.voice.dir / "script.md", "--out", self.out, "--config", self.voice.config)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--engine", done.stderr)

    def test_the_draft_voice_runs_the_pinned_version_in_its_own_environment(self):
        """The first run installs it; the next one finds it."""
        ran = []

        def fake(command, **more):
            ran.append((command, more.get("env") or {}))
            if "venv" in command:
                python = voiceover.hf_version.os.path.join(command[-1], *(("Scripts", "python.exe") if voiceover.os.name == "nt" else ("bin", "python")))
                Path(python).parent.mkdir(parents=True)
                Path(python).touch()
            if "tts" in command:
                sf.write(command[command.index("--output") + 1], buzz(1.0), 24000)
            return subprocess.CompletedProcess(command, 0)
        home = {"HOME": str(self.voice.dir), "USERPROFILE": str(self.voice.dir)}
        out = str(self.voice.dir / "a.wav")
        with mock.patch.dict(voiceover.os.environ, home), mock.patch("voiceover.subprocess.run", fake), mock.patch("voiceover.hf_version.node_problem", lambda: None), \
                mock.patch("voiceover.hf_version.shutil.which", lambda name: name):
            voiceover.os.environ.pop("HYPERFRAMES_PYTHON", None)
            voiceover.hf_engine("One line.", None, out)
            voiceover.hf_engine("One line.", None, out)
        said = [(c, e) for c, e in ran if "tts" in c]
        self.assertEqual((len(ran), len(said)), (4, 2))
        self.assertIn(f"hyperframes@{voiceover.hf_version.VERSION}", said[0][0])
        self.assertIn("draft-voice-env", said[0][1]["HYPERFRAMES_PYTHON"])
        self.assertTrue(any(a.startswith("kokoro-onnx==") for a in ran[1][0]))

    def test_dry_run_prints_what_the_voice_will_say(self):
        shown = self.say("Opus is 40 times faster \u2014 really.\n\n[VISUAL: chart]", "--dry-run")
        self.assertIn("[001] generate Opus is forty times faster, really.", shown)
        self.assertIn("1 production notes filed", shown)
        self.assertFalse(self.out.exists())

    def test_the_disclosure_travels_with_the_narration(self):
        self.voice.write_config(disclosure={"default": {"text": "Voice model."}, "youtube": {"placement": "none"}})
        self.say("One line.")
        self.assertEqual(read_json(self.out / "narration.json")["disclosure"],
                         {"default": {"text": "Voice model.", "placement": "description"}, "youtube": {"text": "Voice model.", "placement": "none"}})

    def test_rehearsal_is_a_silent_captioned_video_and_a_short_card(self):
        self.say("\n\n".join(f"Point {n}." for n in range(1, 13)), "--rehearsal")
        probe = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type:format=duration", "-of", "csv=p=0", str(self.out / "rehearsal.mp4")],
                               capture_output=True, text=True, encoding="utf-8").stdout.split()
        self.assertEqual(probe[0], "video")
        self.assertEqual(len(probe), 2)
        self.assertAlmostEqual(float(probe[1]), read_json(self.out / "narration.json")["duration"], delta=0.1)
        self.assertLess(len((self.out / "CARD.md").read_text(encoding="utf-8").splitlines()), 12)

    def test_a_remote_voice_sends_the_worker_and_pins_its_identity(self):
        done = tool("voice_profile.py", "config", "creator-voice", "--write", "--host", "gpu-box", "--config", self.voice.config)
        self.assertEqual(done.returncode, 0, done.stderr)
        sent = []

        def host(cmd, *a, **k):
            sent.append(cmd)
            if cmd[0] == "scp" and "job.json" in " ".join(cmd):
                job = read_json(cmd[2])
                self.assertEqual(job["voice"]["reference_id"], "ref-short")
                results = {i["id"]: {"ok": True, "text_sha256": voiceover.hashlib.sha256(i["text"].encode()).hexdigest()} for i in job["items"]}
                write_json(Path(cmd[2]).parent / "results.json", results)
                for i in results:
                    sf.write(Path(cmd[2]).parent / f"{i}.wav", voiceover.np.zeros(2400) + 0.01, 24000)
            return subprocess.CompletedProcess(cmd, 0)

        with mock.patch("voiceover.subprocess.run", side_effect=host), mock.patch("voiceover.lufs", return_value=-24.0):
            self.say("One line.", "--story-slug", "story", "--producer-callsign", "me")
        flat = " ".join(" ".join(c) for c in sent)
        self.assertIn("gpu-box:editbay-tts/story--me/", flat)
        self.assertIn("voice_clone_worker.py", flat)


if __name__ == "__main__":
    unittest.main()
