"""Every sentence is checked for its words and its sound, and the best take wins, not the newest
(tools/voiceover_check.py, voice_takes.py)."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voice_fixture import TOOLS, Voice, read_json, tool, write_json  # noqa: E402

from voiceover import plan, sentences_of  # noqa: E402


class Check(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.voice = Voice(tmp.name).ready()
        self.out = self.dir / "narration"

    def say(self, script, *args, code=0):
        path = self.dir / "script.md"
        path.write_text(script, encoding="utf-8")
        done = tool("voiceover.py", path, "--out", self.out, "--config", self.voice.config, *args)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout

    def script_only(self, script):
        """A narration with timings and no audio: the word checks need no takes."""
        lines = plan([(None, sentences_of(script))], None, 7)
        self.out.mkdir()
        write_json(self.out / "narration.json", {"sentences": [
            {**line, "start": 4.0 * k + 0.3, "end": 4.0 * k + 3.9, "file": f"takes/{line['id']}/01.wav"} for k, line in enumerate(lines)]})

    def check(self, heard=None, *args):
        """Check against a transcript that hears each sentence as written, or as `heard` says."""
        words = []
        for s in read_json(self.out / "narration.json")["sentences"]:
            said = (heard or {}).get(s["i"], s["text"]).split()
            step = (s["end"] - s["start"]) / max(len(said), 1)
            words += [[round(s["start"] - 0.25 + k * step, 2), round(s["start"] - 0.25 + (k + 1) * step, 2), " " + w, 0.9] for k, w in enumerate(said)]
        write_json(self.dir / "t.json", {"segments": [{"words": words}]})
        return tool("voiceover_check.py", self.out / "narration.json", self.dir / "t.json", *args)

    def test_a_dropped_never_fails_and_numbers_as_digits_pass(self):
        self.script_only("It costs two hundred dollars a year. You should never delete the lock file while another job is still running. Qwen runs in fixed point.")
        good = self.check({1: "It costs $200 a year.", 2: "You should never delete the lock file while another job is still running."})
        self.assertEqual(good.returncode, 0, good.stdout)
        for number, wrong in ((2, "You should delete the lock file while another job is still running."), (3, "Quinn runs in fixed point."),
                              (3, "Qwen runs and fixed point."), (1, "It costs $300 a year.")):
            bad = self.check({number: wrong})
            self.assertEqual(bad.returncode, 1, wrong)
            self.assertIn(f"--redo {number}\n", bad.stdout)
        self.assertEqual(self.check({2: "You should delete the lock file while another job is still running."}, "--max-wer", "0.1").returncode, 0)

    def test_words_at_a_sentence_edge_stay_with_their_sentence(self):
        self.script_only("Press the time stamp. But wait for two hundred frames. Fifty percent is enough. Stop.")
        self.assertEqual(self.check({1: "Press the timestamp.", 2: "But wait for 200 frames.", 3: "50 % is enough."}).returncode, 0)
        self.assertIn("--redo 2\n", self.check({1: "Press the timestamp.", 2: "Wait for 200 frames."}).stdout)
        self.assertIn("--redo 4\n", self.check({4: ""}).stdout)

    def test_word_times_carry_the_written_words(self):
        self.script_only("Opus is 40 times faster. It raised $3.2 billion.")
        self.assertIn("forty times", read_json(self.out / "narration.json")["sentences"][0]["spoken"])
        self.assertEqual(self.check({1: "Opus is forty times faster.", 2: "It raised three point two billion dollars."}).returncode, 0)
        words = read_json(self.out / "words.words.json")
        self.assertEqual([w["text"] for w in words], "Opus is 40 times faster. It raised $3.2 billion.".split())
        self.assertTrue(all(a["start"] <= a["end"] <= b["start"] + 1e-6 for a, b in zip(words, words[1:])), words)

    def test_each_signal_fault_raises_its_own_flag(self):
        self.say("This is a clean plain sentence. This CLIP is a loud sentence. This GAP is a split sentence. "
                 "This RUSH is a quick sentence. This QUIET is a soft sentence.")
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stdout)
        flags = [read_json(self.out / s["file"].replace(".wav", ".json"))["check"]["flags"] for s in read_json(self.out / "narration.json")["sentences"]]
        self.assertEqual(flags[0], [])
        for found, name in zip(flags[1:], ("clipped", "2.0 s silence inside", "fast (2", "6.0 LU quieter")):
            self.assertTrue(any(name in f for f in found), (name, found))

    def test_the_command_brings_what_measuring_a_take_needs(self):
        self.say("It costs two hundred dollars a year.")
        self.check()
        clean = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")}
        done = subprocess.run([shutil.which("uv"), "run", TOOLS / "voiceover_check.py", self.out / "narration.json", self.dir / "t.json"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=clean)
        self.assertNotIn("ModuleNotFoundError", done.stderr)
        self.assertIn("wpm", done.stdout)
        self.assertIn("check", read_json(next(self.out.glob("takes/*/01.json"))))

    def test_the_same_fault_twice_points_at_the_checker(self):
        self.say("The Vertices are drawn first.")
        heard = {1: "The Virkities are drawn first."}
        self.assertNotIn("not the voice", self.check(heard).stdout)
        self.say("The Vertices are drawn first.", "--redo", "1")
        again = self.check(heard).stdout
        self.assertIn("not the voice", again)
        self.assertIn("the recogniser wrote: The Virkities are drawn first.", again)

    def test_the_better_take_wins_over_the_newer_one(self):
        script = "Vertices snap to the nearest pixel. A second plain sentence here."
        self.say(script)
        self.assertIn("without a check", tool("voice_takes.py", "select", self.out).stdout)
        self.assertEqual(self.check().returncode, 0)
        self.say(script, "--redo", "1")
        self.check({1: "Virkities snap to the nearest pixel."})
        done = tool("voice_takes.py", "select", self.out)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("take 01 of 2", done.stdout)
        self.assertIn("0 wrong words against 1", done.stdout)
        self.assertEqual([s["take"] for s in read_json(self.out / "narration.json")["sentences"]], [1, 1])
        self.assertIn("(0 generated)", self.say(script))

    def test_a_transcript_of_the_last_take_is_not_used_for_this_one(self):
        self.say("One plain sentence here.")
        self.check()
        old = (self.dir / "t.json").stat().st_mtime
        self.say("One plain sentence here.")
        self.assertEqual(tool("voiceover_check.py", self.out / "narration.json", self.dir / "t.json").returncode, 0)
        self.say("One plain sentence here.", "--redo", "1")
        os.utime(self.out / "narration.wav", (old + 5, old + 5))
        stale = tool("voiceover_check.py", self.out / "narration.json", self.dir / "t.json")
        self.assertEqual(stale.returncode, 1)
        self.assertIn("Transcribe narration.wav again", stale.stderr)

    def test_a_fault_no_take_fixes_keeps_the_result_open(self):
        self.say("This GAP is a split sentence.")
        self.check()
        done = tool("voice_takes.py", "select", self.out)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--redo 1", done.stdout)


if __name__ == "__main__":
    unittest.main()
