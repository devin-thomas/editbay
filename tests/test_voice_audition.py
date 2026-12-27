"""The same lines from every candidate, resumable, scored, and one page to choose on (tools/voice_audition.py)."""
from pathlib import Path
import re
import sys
import tempfile
import unittest

import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voice_fixture import ROOT, Voice, read_json, tool, write_json  # noqa: E402

import voice_audition  # noqa: E402
from fake_voice_worker import buzz  # noqa: E402


class Audition(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.voice = Voice(tmp.name).ready()
        self.out = self.voice.home / "audition"

    def go(self, command, *args, code=0):
        done = tool("voice_audition.py", command, *args, "--config", self.voice.config)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout

    def test_the_matrix_continues_scores_and_makes_one_page(self):
        lines = write_json(self.voice.dir / "lines.json", {"seeds": [1101, 2202], "lines": [
            {"id": "L1", "text": "One short line."}, {"id": "L2", "text": "It cost $5 in 1991."}]})
        run = ("run", "--voice", "creator-voice", "--references", "ref-short,ref-long", "--lines", lines)
        self.assertIn("8 takes written, 8 in", self.go(*run))
        self.assertIn("0 takes written, 8 in", self.go(*run))
        takes = voice_audition.takes_in(self.out)
        heard = {t: m["text"] for t, m in takes.items()}
        spoiled = next(t for t in takes if "ref-long" in t and "L2" in t)
        heard[spoiled] = "It cost $5 in 1981."
        table = self.go("check", self.out, "--transcripts", write_json(self.voice.dir / "heard.json", heard))
        self.assertRegex(table, r"ref-long-icl-sentence\s+4\.\d s\s+4\s+1 ")
        self.assertRegex(table, r"ref-short-icl-sentence\s+2\.\d s\s+4\s+0 ")
        self.go("page", self.out)
        page = (self.out / "audition.html").read_text(encoding="utf-8")
        self.assertEqual(page.count("<audio"), 8 + 2)
        self.assertEqual(page.count("<details>"), 8)
        self.assertNotIn("<details open", page)
        self.assertNotIn(" checked", re.sub(r"<script>.*</script>", "", page, flags=re.S))
        self.assertNotRegex(re.sub(r"<details>.*?</details>|<script>.*</script>|base64,[^\"]*", "", page, flags=re.S), "wpm|ref-short")

    def test_settings_and_request_size_are_factors(self):
        lines = write_json(self.voice.dir / "lines.json", {"seeds": [7], "lines": [{"id": "one", "text": "A single sentence."},
                                                                                  {"id": "two", "text": "A first one. A second one."}]})
        out = self.go("run", "--voice", "creator-voice", "--references", "ref-short", "--setting", "non_streaming_mode=false,true",
                      "--requests", "whole,sentence", "--lines", lines)
        self.assertIn("8 takes written", out)
        takes = voice_audition.takes_in(self.out).values()
        self.assertEqual({(t["settings"]["non_streaming_mode"], t["requests"]) for t in takes}, {(a, b) for a in (False, True) for b in ("whole", "sentence")})
        self.assertEqual({len(t["request"]["parts"]) for t in takes}, {1, 2})

    def test_likeness_records_the_range_and_names_another_voice(self):
        self.go("run", "--voice", "creator-voice", "--references", "ref-short", "--seeds", "7", "--limit", "2")
        self.go("likeness", self.out, "--voice", "creator-voice")
        self.assertGreater(read_json(self.voice.home / "profile.json")["likeness_low"], 0)
        script = self.voice.dir / "script.md"
        script.write_text("One plain sentence. Another plain sentence.", encoding="utf-8")
        narration = self.voice.dir / "narration"
        self.assertEqual(tool("voiceover.py", script, "--out", narration, "--config", self.voice.config).returncode, 0)
        self.go("likeness", narration, "--voice", "creator-voice")
        stranger = narration / read_json(narration / "narration.json")["sentences"][1]["file"]
        sf.write(stranger, buzz(2.0, hz=1500), 24000, subtype="FLOAT")
        found = self.go("likeness", narration, "--voice", "creator-voice", code=1)
        self.assertIn(stranger.parent.name, found)
        self.assertEqual(found.count("another voice"), 1)

    def test_the_shipped_lines_and_spec_are_usable(self):
        assets = ROOT / "skills" / "voice-clone" / "assets"
        self.assertEqual(len(read_json(assets / "audition-lines.json")["lines"]), 6)
        for ref in read_json(assets / "references.example.json")["references"]:
            self.assertEqual({"id", "label", "raw", "start_s", "end_s", "text"}, set(ref))


if __name__ == "__main__":
    unittest.main()
