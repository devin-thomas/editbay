"""Captions against the voice (tools/caption_sync.py)."""
import json
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media import WORDS, clip, folder, srt, tool, voice, words_json  # noqa: E402
import captions  # noqa: E402
from verify_report import run_tool  # noqa: E402

LINES = [(0.40, 1.30, "every check runs"), (1.90, 2.80, "each fault shows"), (3.50, 4.40, "then it passes")]
moved = lambda d: [(a + d, b + d, t) for a, b, t in LINES]


def setUpModule():
    global DIR, SOUND, HEARD
    DIR = folder()
    SOUND = voice(DIR / "voice.wav")
    # What Whisper does: the first word after a pause is stamped a quarter second early.
    HEARD = words_json(DIR / "heard.json", [(a - 0.25 if a in (0.40, 1.90, 3.50) else a, b, t) for a, b, t in WORDS])


def tearDownModule():
    shutil.rmtree(DIR, ignore_errors=True)


class CaptionGate(unittest.TestCase):
    def faults(self, lines, *args):
        code, text = tool("caption_sync.py", SOUND, srt(DIR / "c.srt", lines), "--json", DIR / "c.json", *args)
        found = json.loads((DIR / "c.json").read_text(encoding="utf-8"))["faults"]
        self.assertEqual(code, int(bool(found)), text)
        return found

    def test_captions_on_their_words_pass_with_and_without_a_transcript(self):
        self.assertEqual([], self.faults(LINES))
        self.assertEqual([], self.faults(LINES, "--heard", HEARD))

    def test_early_and_late_captions_fail(self):
        for args in ((), ("--heard", HEARD)):
            self.assertEqual(3, len(self.faults(moved(-0.3), *args)))
            self.assertIn("after its first word", self.faults(moved(0.3), *args)[0]["text"])

    def test_captions_copied_from_the_transcript_fail_although_the_two_agree(self):
        self.assertEqual(3, len(self.faults(moved(-0.25), "--heard", HEARD)))

    def test_one_late_line_is_named(self):
        found = self.faults([LINES[0], moved(0.4)[1], LINES[2]], "--heard", HEARD)
        self.assertEqual(["'each fault shows'"], [f["text"].split(" shows 0")[0] for f in found])

    def test_fix_moves_the_lines_onto_their_words(self):
        for name in ("fixed.srt", "fixed.vtt"):
            code, text = tool("caption_sync.py", SOUND, srt(DIR / "c.srt", moved(-0.3)), "--heard", HEARD, "--fix", DIR / name)
            self.assertEqual(code, 0, text)
            self.assertEqual(0, tool("caption_sync.py", SOUND, DIR / name)[0])

    def test_captions_of_another_file_fail(self):
        self.assertIn("none of the", self.faults([(20, 21, "something else entirely")], "--heard", HEARD)[0]["text"])

    def test_drift_in_the_last_third_is_reported(self):
        words = [(0.4 + k * 0.5, 0.65 + k * 0.5, f"word{k}") for k in range(24)]
        sound = voice(DIR / "drift.wav", words, length=13.0)
        lines = [(a + 0.012 * k, b + 0.012 * k, t) for k, (a, b, t) in enumerate(words)]
        code, text = tool("caption_sync.py", sound, srt(DIR / "d.srt", lines))
        self.assertEqual(code, 1)
        self.assertIn("the last third of the captions runs +0.2", text)

    def test_a_burned_in_word_file_is_grouped_into_lines(self):
        self.assertEqual(0, tool("caption_sync.py", clip(DIR / "v.mp4", audio=SOUND), words_json(DIR / "w.json"))[0])
        self.assertEqual(1, tool("caption_sync.py", SOUND, words_json(DIR / "w.json", shift=-0.3))[0])

    def test_a_word_file_is_grouped_the_way_the_scaffold_burns_it(self):
        """In its own environment, on words the two groupings used to split differently."""
        words = [(0.4 + k * 0.35, 0.65 + k * 0.35, t) for k, t in enumerate("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima".split())]
        said = words_json(DIR / "said.json", words)
        burned = len(captions.group(captions.load_words(str(said)), 24))
        self.assertGreater(burned, 2)   # the other grouping made two lines of seven words
        self.assertIn(f"of {burned} lines", run_tool("caption_sync.py", SOUND, said, "--max-chars", 24)[1])

    def test_fix_moves_the_words_a_composition_burns(self):
        late = words_json(DIR / "late.json", shift=0.3)
        self.assertEqual(1, tool("caption_sync.py", SOUND, late, "--heard", HEARD)[0])
        self.assertEqual(0, tool("caption_sync.py", SOUND, late, "--heard", HEARD, "--fix", late)[0])
        self.assertEqual(0, tool("caption_sync.py", SOUND, late, "--heard", HEARD)[0])
        self.assertEqual([w["text"] for w in json.loads(late.read_text(encoding="utf-8"))], [t for _, _, t in WORDS])


if __name__ == "__main__":
    unittest.main()
