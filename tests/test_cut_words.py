"""The cut proves its words: a word sits on its own sound, and a render that says more or less than words.cut.json fails."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from cut_media import run, tool, transcript, voice, wav

cp, ke, sp, td = tool("cut_plan"), tool("keep_edges"), tool("speech"), tool("transcript_diff")

# A flubbed line and its restart. The recogniser stamped the restart's "You" in the pause, up to the frame its sound starts on.
SPOKEN = [(0.3, 1.4), (2.2, 4.0), (5.23, 6.9)]
FLUB = [(0.3, 0.8, "Save"), (0.8, 1.4, "time."), (2.2, 2.4, "You"), (2.4, 2.7, "only"), (2.7, 3.0, "need"), (3.0, 3.4, "three,"),
        (3.4, 4.0, "wait."), (4.78, 5.22, "You"), (5.22, 5.46, "only"), (5.46, 5.72, "need"), (5.72, 6.0, "three"), (6.0, 6.9, "tools.")]


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.addCleanup(setattr, ke, "asr_backend", ke.asr_backend)

    def take(self):
        return wav(self.dir / "take.wav", voice(SPOKEN, 8)), transcript(self.dir / "take.json", FLUB)

    def reconciled(self, words, spans, seconds=8):
        audio = wav(self.dir / "a.wav", voice(spans, seconds))
        r = run("reconcile.py", "--primary", transcript(self.dir / "t.json", words), "--audio", audio, "--out", self.dir / "final")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return [(w["text"], w["start"], w["end"]) for w in json.loads((self.dir / "final.words.json").read_text(encoding="utf-8"))]


class Onsets(Files):
    def test_a_word_stamped_in_the_pause_before_its_sound_moves_onto_it(self):
        got = self.reconciled(FLUB, SPOKEN)
        (_, start, end), (_, after, until) = got[7], got[8]
        self.assertAlmostEqual(start, 5.23, delta=0.03)
        self.assertGreaterEqual(end - start, 0.05)
        self.assertGreaterEqual(after, end)
        self.assertGreaterEqual(until - after, 0.05)
        self.assertEqual([w for w, _, _ in got], [w for _, _, w in FLUB])

    def test_words_already_on_their_sound_stay_where_they_are(self):
        words = [(0.3, 0.8, "Save"), (0.8, 1.4, "time."), (2.2, 2.4, "You"), (2.4, 4.0, "only")]
        self.assertEqual(self.reconciled(words, SPOKEN[:2]), [(w, a, b) for a, b, w in words])

    def test_a_word_far_from_any_sound_is_not_put_on_the_next_one(self):
        got = self.reconciled([(0.3, 1.4, "time."), (2.0, 2.4, "Wait,"), (5.23, 6.9, "so")], [SPOKEN[0], SPOKEN[2]])
        self.assertEqual(got[1], ("Wait,", 2.0, 2.4))

    def test_the_first_word_after_a_removed_flub_is_in_the_words_of_the_cut(self):
        media, words = self.take()
        with contextlib.redirect_stdout(io.StringIO()):
            cp.main([str(x) for x in (words, "--media", media, "--out", self.dir / "cut", "--implicit-retakes", "apply", "--asr", "off")])
        said = [w["text"] for w in json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))]
        self.assertEqual(said, "Save time. You only need three tools.".split())


class Render(Files):
    """The render says 'You only need' from 1.3 s, after a pause."""
    HEARD = [(0.1, 0.9, "time."), (0.95, 1.29, "You"), (1.29, 1.6, "only"), (1.6, 2.4, "need")]

    def diff(self, expected, heard, second=None, spans=((0.1, 0.9), (1.3, 2.4))):
        """second: what a reader that gets only the voice hears; None when nothing may be read again."""
        def reader(*_):
            if second is None:
                self.fail("a model was loaded")
            return "fake", lambda x, prompt=None: [(0.1, 0.2, w) for w in second.split()]
        ke.asr_backend = reader
        media = wav(self.dir / "cut.wav", voice(spans, 3))
        for name, words in (("words.cut", expected), ("heard", heard)):
            (self.dir / f"{name}.json").write_text(json.dumps([{"text": w, "start": a, "end": b} for a, b, w in words]), encoding="utf-8")
        argv, out, code = sys.argv, io.StringIO(), None
        sys.argv = ["transcript_diff.py", *map(str, (self.dir / "words.cut.json", self.dir / "heard.json", "--media", media, "--json", self.dir / "d.json"))]
        try:
            with contextlib.redirect_stdout(out):
                td.main()
        except SystemExit as e:
            code = e.code
        finally:
            sys.argv = argv
        return code, out.getvalue()

    def edl(self):
        """The cut list beside words.cut.json, with a source whose second keep starts after a pause."""
        media, words = self.take()
        (self.dir / "edl.json").write_text(json.dumps({"source": "take.wav", "fps": 30, "keep": [{"in": 0.5, "out": 1.5}, {"in": 5.1, "out": 7.0}],
                                                       "made_from": {"transcripts": [{"path": "take.json", "sha256": "x"}],
                                                                     "sources": [{"path": "take.wav"}]}}), encoding="utf-8")

    def test_a_word_the_render_says_and_the_list_lacks_fails_with_the_command_that_repairs_it(self):
        self.edl()
        code, out = self.diff([w for w in self.HEARD if w[2] != "You"], self.HEARD, second="You only need")
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"FINDING +1\.\d+s extra: expected '' heard 'You'")
        fix = next(line for line in out.splitlines() if line.startswith("fix: "))
        self.assertRegex(fix, r"transcribe_faster_whisper\.py \S*take\.wav --range [\d.]+-[\d.]+\S* --verbatim --into \S*take\.json && .*cut_plan\.py --replan "
                              r"\S*edl\.json && .*cut_render\.py \S*edl\.json")
        start, end = map(float, fix.split("--range ")[1].split()[0].split("-"))   # the one keep that holds the word
        self.assertTrue(4.0 < start < 5.0 and 6.9 < end, (start, end))   # the pause that holds the mistimed word goes too

    def test_a_long_keep_is_read_again_between_two_pauses_around_the_word(self):
        said = [(k * 0.5, k * 0.5 + (0.3 if k % 6 == 5 else 0.5), f"w{k}") for k in range(90)]
        wav(self.dir / "long.wav", voice([(a, b) for a, b, _ in said], 46))
        (self.dir / "edl.json").write_text(json.dumps({"source": "long.wav", "fps": 30, "keep": [[0, 45]], "made_from": {
            "transcripts": [{"path": "t.json"}], "sources": [{"path": "long.wav"}]}}), encoding="utf-8")
        self.assertIn("--range 17.90-23.90 ", td.repair_command(str(self.dir / "edl.json"), [20.2], said))

    def test_a_word_invented_over_a_pause_passes(self):
        code, out = self.diff([w for w in self.HEARD if w[2] != "You"], self.HEARD, second="only need")
        self.assertEqual(code, 0, out)

    def test_a_word_heard_where_nobody_speaks_passes_without_reading_again(self):
        heard = [(0.1, 0.9, "time."), (2.6, 2.9, "Thanks")]
        code, out = self.diff(heard[:1], heard, spans=((0.1, 0.9),))
        self.assertEqual(code, 0, out)

    def test_a_listed_word_the_render_never_says_fails_with_the_command(self):
        self.edl()
        code, out = self.diff(self.HEARD, [w for w in self.HEARD if w[2] != "You"])
        self.assertEqual(code, 1)
        self.assertIn("missing: expected 'You'", out)
        self.assertIn("--replan", out)

    def test_the_same_words_pass(self):
        self.assertEqual(self.diff(self.HEARD, self.HEARD)[0], 0)

    def test_extra_words_without_the_sound_ask_for_it(self):
        for name, words in (("e", self.HEARD[2:]), ("h", self.HEARD)):
            (self.dir / f"{name}.json").write_text(json.dumps([{"text": w, "start": a, "end": b} for a, b, w in words]), encoding="utf-8")
        r = run("transcript_diff.py", self.dir / "e.json", self.dir / "h.json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--media", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
