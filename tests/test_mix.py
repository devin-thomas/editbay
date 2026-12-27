"""mix.py: one music source at a time, effects that duck the bed and are heard, the voice on top, a song left alone.

Run from the editbay root: python -m unittest tests.test_mix -v
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG  # noqa: E402


def synth(path, expr, seconds):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='{expr}':s=48000:d={seconds}", "-c:a", "pcm_s24le", str(path)], check=True)


def rms_db(path, a, b):
    y, sr = sf.read(path, always_2d=True)
    return 20 * np.log10(np.sqrt(np.mean(y[int(a * sr):int(b * sr)] ** 2)) + 1e-9)


class Mix(unittest.TestCase):
    """A two-sentence voice (1.0-3.0 s and 4.0-6.0 s) over an 8 s bed."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = d = Path(cls.tmp.name)
        voiced = "+".join(f"sin(2*PI*{180 * k}*t)/{k}" for k in range(1, 10))
        synth(d / "voice.wav", f"0.12*({voiced})*(0.7+0.3*sin(2*PI*4*t))*(between(t,1,3)+between(t,4,6))", 7)
        synth(d / "bed.wav", "0.12*(sin(2*PI*220*t)+sin(2*PI*330*t)+sin(2*PI*1100*t))", 8)
        synth(d / "click.wav", "0.7*(random(0)*2-1)*exp(-t/0.03)", 0.3)
        synth(d / "late.wav", "0.7*(random(0)*2-1)*exp(-(t-0.5)/0.03)*gte(t,0.5)", 0.8)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def mix(self, *args, cues=None, beds=None, voice=True, duration=8):
        cmd = [sys.executable, str(ROOT / "tools/mix.py"), "--out", self.dir / "mix.wav", "--duration", duration]
        if voice:
            cmd += ["--voice", self.dir / "voice.wav"]
        if cues is not None:
            (self.dir / "cues.json").write_text(json.dumps(cues), encoding="utf-8")
            cmd += ["--sfx", self.dir / "cues.json"]
        if beds is not None:
            (self.dir / "beds.json").write_text(json.dumps({"beds": beds}), encoding="utf-8")
            cmd += ["--music-map", self.dir / "beds.json"]
        r = subprocess.run([str(x) for x in [*cmd, *args]], capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        return r.returncode, r.stdout + r.stderr

    def report(self):
        return json.loads((self.dir / "mix.wav.loudness.json").read_text(encoding="utf-8"))[0]

    def cue(self, t, name="click.wav", **extra):
        return {"t": t, "file": str(self.dir / name), **extra}

    def test_default_ducking_keeps_every_sentence_clear_of_the_bed(self):
        code, out = self.mix("--music", self.dir / "bed.wav")
        self.assertEqual(code, 0, out)
        under = self.report()["bed_under_voice"]
        self.assertEqual(len(under["sentences"]), 2)
        self.assertGreaterEqual(under["min_db"], 12)

    def test_words_become_sentences_whichever_file_they_come_from(self):
        said = [("Bring", 1.0, 1.5), ("it", 1.6, 2.2), ("home.", 2.3, 3.0), ("Then", 4.0, 5.0), ("rest.", 5.1, 6.0)]
        words = [{"text": t, "start": a, "end": b} for t, a, b in said]
        sentences = [{"text": "Bring it home.", "start": 1.0, "end": 3.0}, {"text": "Then rest.", "start": 4.0, "end": 6.0}]
        for data in (words, sentences, {"sentences": sentences}, [{"word": w["text"], "start": w["start"], "end": w["end"]} for w in words]):
            (self.dir / "said.json").write_text(json.dumps(data), encoding="utf-8")
            code, out = self.mix("--music", self.dir / "bed.wav", "--sentences", self.dir / "said.json")
            self.assertEqual(code, 0, out)
            self.assertEqual([(s["start"], s["end"]) for s in self.report()["bed_under_voice"]["sentences"]], [(1.0, 3.0), (4.0, 6.0)])

    def test_a_loud_bed_fails_with_the_sentence_and_the_duck_that_fixes_it(self):
        code, out = self.mix("--music", self.dir / "bed.wav", "--music-gain", 0, "--duck", 0)
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"FAIL sentence 1\.0\d-3\.0\d s: bed -?[\d.]+ LU under the voice")
        fix = float(out.split("Fix: --duck ")[1].split()[0])
        code, out = self.mix("--music", self.dir / "bed.wav", "--music-gain", 0, "--duck", fix)
        self.assertEqual(code, 0, out)

    def test_overlapping_beds_are_named_with_the_change_to_make(self):
        beds = [{"file": "bed.wav", "from": 0, "to": 5}, {"file": "bed.wav", "from": 3, "to": 8}]
        code, out = self.mix(beds=beds)
        self.assertEqual(code, 1, out)
        self.assertIn("overlap 2.00 s", out)
        self.assertIn('"to": 3', out)

    def test_beds_with_a_splice_and_a_lift_mix(self):
        beds = [{"file": "bed.wav", "from": 0, "to": 3.5, "gain_db": -20},
                {"file": "bed.wav", "from": 3.5, "to": 8, "start": 3.0, "splice": True, "gain_db": -20,
                 "points": [[6.2, 0], [6.4, 8]]}]
        code, out = self.mix(beds=beds, voice=False)
        self.assertEqual(code, 0, out)
        stem = self.dir / "mix.wav.stems/music.wav"
        self.assertGreater(rms_db(stem, 6.6, 7.0) - rms_db(stem, 5.0, 6.0), 7)
        self.assertGreater(rms_db(stem, 3.4, 3.6), rms_db(stem, 2.0, 3.0) - 3, "the splice dipped")

    def test_a_solo_effect_drops_the_bed_out_around_it(self):
        code, out = self.mix("--music", self.dir / "bed.wav", cues=[self.cue(7.0, solo=True)])
        self.assertEqual(code, 0, out)
        stem = self.dir / "mix.wav.stems/music.wav"
        self.assertLess(rms_db(stem, 6.9, 7.1), -40)
        self.assertGreater(rms_db(stem, 0.2, 0.8), -35)

    def test_a_buried_effect_and_a_shouting_effect_fail_with_their_gain(self):
        code, out = self.mix("--music", self.dir / "bed.wav", cues=[self.cue(7.0, gain_db=-45, id="buried"),
                                                                   self.cue(2.0, gain_db=12, id="shout")])
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"FAIL cue buried at 7\.00 s: .*masked.*\"gain_db\"")
        self.assertRegex(out, r"FAIL cue shout at 2\.00 s: .*over the voice.*\"gain_db\"")

    def test_a_crowd_of_effects_is_flagged(self):
        code, out = self.mix(cues=[self.cue(0.5 + 0.7 * i, gain_db=-12) for i in range(10)], voice=False)
        self.assertIn("warning: 10 effects inside 10 s", out)

    def test_an_effect_lands_by_its_loudest_moment_and_one_cut_off_is_reported(self):
        code, out = self.mix(cues=[self.cue(7.0, "late.wav")], voice=False)
        stem = self.dir / "mix.wav.stems/sfx.wav"
        self.assertGreater(rms_db(stem, 6.98, 7.05), -30, out)
        self.assertLess(rms_db(stem, 6.0, 6.95), -60)
        code, out = self.mix(cues=[self.cue(7.0, "late.wav", align="start", len=0.3, id="cut")], voice=False)
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"cue cut at 7\.00 s: .*not heard")

    def test_nothing_sounds_before_a_songs_first_note(self):
        synth(self.dir / "song.wav", "0.3*sin(2*PI*262*t)*gte(t,0.5)", 8)   # half a second of silence, then the note
        args = ("--music", self.dir / "song.wav", "--song", "--music-offset", 1.0)
        code, out = self.mix(*args, cues=[self.cue(0.4, id="swell")], voice=False)
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"cue swell sounds at 0\.\d\d s, before the song's first note at 1\.50 s")
        code, out = self.mix(*args, cues=[self.cue(2.0)], voice=False)
        self.assertNotIn("before the song", out)
        self.assertEqual(self.report()["mode"], "linear")

    def test_a_sting_over_a_playing_bed_is_reported(self):
        code, out = self.mix("--music", self.dir / "bed.wav", cues=[self.cue(7.0, sting=True)])
        self.assertEqual(code, 1, out)
        self.assertIn("no sting while a bed plays", out)

    def test_audition_writes_one_preview_per_track(self):
        synth(self.dir / "other.wav", "0.2*sin(2*PI*400*t)", 8)
        out_dir = self.dir / "previews"
        r = subprocess.run([sys.executable, str(ROOT / "tools/mix.py"), "--out", str(out_dir), "--duration", "8",
                            "--preview-seconds", "4", "--voice", str(self.dir / "voice.wav"), "--audition",
                            str(self.dir / "bed.wav"), str(self.dir / "other.wav")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(p.name for p in out_dir.glob("*.wav")), ["bed.wav", "other.wav"])
        self.assertAlmostEqual(sf.info(out_dir / "bed.wav").duration, 4.0, delta=0.01)


if __name__ == "__main__":
    unittest.main()
