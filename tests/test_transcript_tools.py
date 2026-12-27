"""reconcile, transcript_diff, transcribe splice: faults found, times set from the audio, joins read on their own."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import numpy as np

from cut_media import ffmpeg, run, tool, transcript, video, voice, wav

rc, td, ke, sp = tool("reconcile"), tool("transcript_diff"), tool("keep_edges"), tool("speech")


def said(text, start=0.0, step=0.4):
    return [(round(start + i * step, 2), round(start + i * step + 0.3, 2), w) for i, w in enumerate(text.split())]


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def reconcile(self, words, *args):
        t = transcript(self.dir / "t.json", words)
        r = run("reconcile.py", "--primary", t, "--out", self.dir / "final", *args)
        return r, json.loads((self.dir / "final.json").read_text(encoding="utf-8"))


class Faults(Files):
    def test_a_phrase_repeated_in_a_row_fails_with_the_range_to_redo(self):
        r, _ = self.reconcile(said("this part is fine") + said("thanks for watching " * 5, 10))
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAULT 11.20-15.90: 'thanks for watching' 5 times in a row", r.stdout)
        self.assertRegex(r.stdout, r"fix, then reconcile again: .*transcribe_faster_whisper.py AUDIO --range 10.70-16.40 --into .*t.json")

    def test_speech_that_repeats_itself_is_not_a_fault(self):
        r, _ = self.reconcile(said("no no no no it is very very good and again and again and again"))
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_a_run_of_words_with_no_length_fails_and_a_single_one_is_repaired(self):
        r, _ = self.reconcile([(0.0, 0.4, "one"), (0.5, 0.5, "two"), (0.5, 0.5, "three"), (0.5, 0.5, "four"), (0.6, 0.9, "five")])
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAULT 0.50-0.50: 3 words with no length", r.stdout)
        r, final = self.reconcile([(0.0, 0.4, "our"), (1.0, 1.0, "lives"), (1.0, 1.4, "forever")])
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(final["segments"][0]["words"][1][:2], [0.6, 1.0])

    def test_a_voice_with_no_words_fails_only_when_it_is_long(self):
        for gap, code in ((3.5, 1), (1.5, 0)):
            audio = wav(self.dir / "a.wav", voice([(0.2, 1.0), (2.0, 2.0 + gap), (7.0, 7.8)], 8))
            r, _ = self.reconcile([(0.2, 1.0, "one."), (7.0, 7.8, "two.")], "--audio", audio)
            self.assertEqual(r.returncode, code, r.stdout)

    def test_the_redone_range_replaces_only_its_own_words(self):
        tf = tool("transcribe_faster_whisper")
        whole = json.loads(transcript(self.dir / "t.json", said("a b c d e f g h i j", 0, 1)).read_text(encoding="utf-8"))
        new = [{"start": 3, "end": 6, "text": "x y", "words": [[2.0, 2.4, " edge", 0.9], [3.2, 3.6, " x", 0.9], [4.5, 5.0, " y", 0.9]]}]
        got = tf.splice(whole, 3.0, 6.0, new)
        self.assertEqual("".join(w[2] for s in got["segments"] for w in s["words"]).split(), "a b c x y g h i j".split())
        self.assertEqual(got["redone"], [[3.0, 6.0]])

    def test_sound_that_starts_after_the_picture_keeps_the_pictures_times(self):
        tf = tool("transcribe_faster_whisper")
        media = video(self.dir / "v.mov", None, 2, 30)
        ffmpeg("-i", media, "-itsoffset", 0.5, "-i", wav(self.dir / "a.wav", voice([(0.2, 1.0)], 1.4)), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
               "-c:a", "pcm_s16le", self.dir / "late.mov")
        self.assertAlmostEqual(sp.Speech(tf.decode(str(self.dir / "late.mov"))).first(0, 2), 0.7, delta=0.03)
        self.assertAlmostEqual(sp.Speech.load(str(self.dir / "late.mov")).first(0, 2), 0.7, delta=0.03)

    def test_a_quiet_take_is_raised_for_the_model_and_a_loud_one_is_not(self):
        tf = tool("transcribe_faster_whisper")
        x = voice([(0, 1)], 1).astype(np.float32)[::3]
        louder, gain = tf.raise_quiet(x * 0.03)
        self.assertGreater(gain, 10)
        self.assertLessEqual(abs(louder).max(), 1)
        self.assertEqual(tf.raise_quiet(x * 2)[1], 0)


class Times(Files):
    def test_a_word_that_starts_in_silence_moves_to_the_onset(self):
        audio = wav(self.dir / "a.wav", voice([(0.4, 1.0), (2.0, 2.5)], 4))
        r, final = self.reconcile([(0.05, 1.0, "first."), (1.65, 3.4, "second.")], "--audio", audio)
        self.assertEqual(r.returncode, 0, r.stdout)
        (a, _, _, _), (b, c, _, _) = final["segments"][0]["words"]
        self.assertAlmostEqual(a, 0.4, delta=0.04)
        self.assertAlmostEqual(b, 2.0, delta=0.04)
        self.assertAlmostEqual(c, 2.55, delta=0.05)
        self.assertIn("| onset | second. 1.65-3.40 |", (self.dir / "final.corrections.md").read_text(encoding="utf-8"))


class Speakers(Files):
    def test_captions_break_and_name_the_speaker_at_each_change(self):
        who = self.dir / "who.json"
        who.write_text(json.dumps([{"start": 0, "end": 1.15, "name": "Ana"}, {"start": 1.15, "end": 9, "name": "Ben"}]), encoding="utf-8")
        self.reconcile(said("is it on it is"), "--speakers", who)
        srt = (self.dir / "final.srt").read_text(encoding="utf-8")
        self.assertIn("00:00:00,000 --> 00:00:01,100\nAna: is it on", srt)
        self.assertIn("00:00:01,200 --> 00:00:01,900\nBen: it is", srt)


class Diff(Files):
    def diff(self, expected, heard, *args):
        for name, words in (("e", expected), ("h", heard)):
            (self.dir / f"{name}.json").write_text(json.dumps([{"text": w, "start": a, "end": b} for a, b, w in words]), encoding="utf-8")
        r = run("transcript_diff.py", self.dir / "e.json", self.dir / "h.json", "--json", self.dir / "d.json", *args)
        return r.returncode, r.stdout, json.loads((self.dir / "d.json").read_text(encoding="utf-8"))

    def test_a_dropped_word_is_named_and_a_late_one_is_measured(self):
        words = said("take one word away and move another later on")
        heard = [w for w in words if w[2] != "away"]
        heard[6] = (heard[6][0] + 0.3, heard[6][1] + 0.3, heard[6][2])
        code, out, got = self.diff(words, heard)
        self.assertEqual(code, 1)
        self.assertEqual([(f["kind"], f["expected"]) for f in got["findings"]], [("missing", "away")])
        self.assertEqual(got["late"], [{"t": 2.8, "word": "later", "offset": 0.3}])
        self.assertIn("offset median +0.00 s", out)

    def test_a_filler_left_in_an_added_clip_fails_and_an_invented_one_does_not(self):
        words = said("thanks for coming")
        heard = words + [(2.0, 2.4, "um"), (2.6, 2.9, "bye")]
        expected = words + [(2.6, 2.9, "bye")]
        self.assertEqual(self.diff(expected, heard)[2]["findings"][0]["kind"], "filler")
        spoken, quiet = wav(self.dir / "s.wav", voice([(0, 1.2), (2.0, 2.9)], 3)), wav(self.dir / "q.wav", voice([(0, 1.2), (2.6, 2.9)], 3))
        self.assertEqual(self.diff(expected, heard, "--media", spoken)[0], 1)
        self.assertEqual(self.diff(expected, heard, "--media", quiet)[0], 0)
        self.assertEqual(self.diff(heard, heard)[0], 0)  # a filler the plan kept is expected

    def test_a_doubled_word_at_a_join_is_found_in_its_own_window(self):
        expected = said("we open the app and it starts", 0, 0.5)
        window = said("open the the app and it", 0.5, 0.4)
        found, _ = td.check_join(expected, window, 1.4, 2.0)
        self.assertEqual([(f["kind"], f["expected"]) for f in found], [("doubled", "the")])
        self.assertEqual(td.check_join(expected, said("open the app and it", 0.5, 0.5), 1.4, 2.0)[0], [])

    def test_a_video_is_transcribed_and_each_join_read_again(self):
        media = wav(self.dir / "cut.wav", voice([(0, 3.5)], 4))
        (self.dir / "cut.render.json").write_text(json.dumps({"joins": [{"t": 1.4, "insert": False}]}), encoding="utf-8")
        words = said("we open the app and it starts", 0, 0.5)
        calls = [words, [(a - 0.0, b, w) for a, b, w in said("we open the the app and it", 0, 0.45)]]
        self.addCleanup(setattr, ke, "asr_backend", ke.asr_backend)
        ke.asr_backend = lambda *a: ("fake", lambda x, prompt=None: calls.pop(0))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            heard, found, *_ = td.listen(str(media), words, "auto", None)
        self.assertEqual([f["kind"] for f in found], ["doubled"])
        self.assertIn("1 joins read again", out.getvalue())

    def test_the_prompt_holds_names_only(self):
        self.assertEqual(td.names(said("Take Spotify, for example. You use Claude.")), "Spotify. Claude.")


class Remote(unittest.TestCase):
    def test_the_remote_run_goes_on_past_a_transcript_with_faults(self):
        with tempfile.TemporaryDirectory() as d:
            wav(Path(d) / "a.wav", voice([(0, 0.5)], 1))
            for shell, want in (("bash", "|| [ $? -eq 3 ]"), ("pwsh", "$LASTEXITCODE -ne 3")):
                (Path(d) / "c.json").write_text(json.dumps({"gpu_host": {"ssh": "h", "shell": shell, "work_root": "/w", "python": "py"}}), encoding="utf-8")
                r = run("asr_remote.py", Path(d) / "a.wav", "--out-dir", Path(d) / "t", "--config", Path(d) / "c.json", "--verbatim", "--dry-run")
                self.assertIn(want, r.stdout, r.stderr)
                self.assertIn("--model large-v3 --verbatim", r.stdout)

    def test_a_project_file_with_other_keys_keeps_the_users_host(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"EDITBAY_CONFIG": str(Path(d) / "user.json")}):
            wav(Path(d) / "a.wav", voice([(0, 0.5)], 1))
            (Path(d) / "user.json").write_text(json.dumps({"gpu_host": {"ssh": "h", "work_root": "/w", "python": "py"}}), encoding="utf-8")
            (Path(d) / "editbay.json").write_text('{"video_generation": "api"}', encoding="utf-8")
            r = run("asr_remote.py", Path(d) / "a.wav", "--out-dir", Path(d) / "t", "--config", Path(d) / "editbay.json", "--dry-run")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
