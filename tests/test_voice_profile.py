"""References are measured and cut by recipe, and one command proves a voice before a job needs it
(tools/voice_refs.py, voice_profile.py)."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from voice_fixture import RATE, REVISION, Voice, read_json, recording, tool, write_json  # noqa: E402

import voice_profile  # noqa: E402
from ffpin import FFMPEG  # noqa: E402
import voice_refs  # noqa: E402


class References(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_measure_finds_the_pauses_and_offers_cuts_in_them(self):
        bursts = recording(self.dir / "take.wav", spans=(4.6, 5.5, 2.0))
        report = voice_refs.measure(self.dir / "take.wav")
        inner = [(a[1], b[0]) for a, b in zip(bursts, bursts[1:])]
        for (start, end), (want_start, want_end) in zip(report["pauses_s"][1:-1], inner, strict=True):
            self.assertAlmostEqual(start, want_start, delta=0.0101)
            self.assertAlmostEqual(end, want_end, delta=0.0101)
        for cut, (_, end) in zip(report["suggested_cuts"], bursts):
            self.assertTrue(end <= cut["end_s"] <= end + 0.4, (cut, end))
        self.assertIsNone(report["hum"])
        self.assertEqual(report["clipped_samples"], 0)

    def test_a_phone_recording_in_m4a_measures_like_its_wav(self):
        recording(self.dir / "take.wav")
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", str(self.dir / "take.wav"), "-c:a", "alac", str(self.dir / "take.m4a")], check=True)
        wav, phone = (voice_refs.measure(self.dir / name) for name in ("take.wav", "take.m4a"))
        self.assertEqual(phone["pauses_s"], wav["pauses_s"])
        self.assertAlmostEqual(phone["lufs"], wav["lufs"], delta=0.1)

    def test_measure_names_hum_and_clipping(self):
        t = np.arange(4 * RATE) / RATE
        noise = np.random.default_rng(1).normal(0, 0.001, len(t))
        sf.write(self.dir / "hum.wav", noise + 0.01 * np.sin(2 * np.pi * 60 * t), RATE, subtype="PCM_24")
        self.assertEqual(voice_refs.measure(self.dir / "hum.wav")["hum"]["hz"], 60)
        sf.write(self.dir / "clip.wav", np.clip(3 * np.sin(2 * np.pi * 200 * t), -1, 1), RATE, subtype="PCM_24")
        self.assertGreater(voice_refs.measure(self.dir / "clip.wav")["clipped_samples"], 1000)

    def test_cut_reaches_the_target_loudness_and_leaves_the_recording_alone(self):
        voice = Voice(self.dir)
        before = (self.dir / "neutral.wav").read_bytes()
        done = voice.cut()
        self.assertEqual(done.returncode, 0, done.stderr)
        refs = read_json(voice.home / "references" / "manifest.json")["references"]
        self.assertEqual((voice.home / "raw" / "neutral.wav").read_bytes(), before)
        for ref in refs.values():
            self.assertLess(ref["source_lufs"], -28)
            self.assertAlmostEqual(ref["lufs"], -24, delta=0.2)
        self.assertEqual((voice.home / "references" / "ref-short.txt").read_text(encoding="utf-8"), "The first sentence.")

    def test_cut_stops_at_the_peak_ceiling(self):
        voice = Voice(self.dir)
        audio, rate = sf.read(self.dir / "neutral.wav")
        audio[rate] = 0.5
        sf.write(self.dir / "neutral.wav", audio, rate, subtype="PCM_24")
        self.assertEqual(voice.cut().returncode, 0)
        ref = read_json(voice.home / "references" / "manifest.json")["references"]["ref-short"]
        self.assertAlmostEqual(ref["peak_dbfs"], -1, delta=0.05)
        self.assertLess(ref["lufs"], -24.2)

    def test_a_changed_recording_is_named_with_both_hashes(self):
        voice = Voice(self.dir)
        voice.cut()
        raw = voice.home / "raw" / "neutral.wav"
        old = voice_refs.sha256_file(raw)
        raw.write_bytes(raw.read_bytes() + b"\0")
        again = tool("voice_refs.py", "cut", voice.home / "references.json", "--store", voice.store)
        self.assertEqual(again.returncode, 1)
        self.assertIn(old, again.stderr)
        self.assertIn(voice_refs.sha256_file(raw), again.stderr)


class Profile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.voice = Voice(tmp.name).ready()

    def run_profile(self, command, *args):
        return tool("voice_profile.py", command, *args, "--config", self.voice.config)

    def test_the_profile_holds_whose_voice_it_is_and_relative_paths(self):
        profile = read_json(self.voice.home / "profile.json")
        self.assertEqual([profile[k] for k in ("speaker", "approved_by", "approved_on", "projects")],
                         ["The creator", "The creator", "2026-01-02", ["channel narration"]])
        self.assertEqual(profile["reference_audio"], "references/ref-short.wav")

    def test_a_new_profile_asks_for_its_facts(self):
        asked = tool("voice_profile.py", "init", "--id", "other", "--store", self.voice.store, "--reference", "ref-short")
        self.assertEqual(asked.returncode, 1)
        for flag in ("--speaker", "--approved-by", "--approved-on"):
            self.assertIn(flag, asked.stderr)

    def test_check_passes_after_approval_and_names_who_approved_it(self):
        self.assertIn("voice_audition.py run", self.run_profile("check", "creator-voice").stdout)
        done = self.run_profile("approve", "creator-voice", "--reference", "ref-long", "--backup", "ref-short", "--why",
                                "closest to the speaker", "--set", "non_streaming_mode=true")
        self.assertEqual(done.returncode, 0, done.stderr)
        profile = read_json(self.voice.home / "profile.json")
        self.assertEqual((profile["reference_id"], profile["backup_reference_id"], profile["settings"]),
                         ("ref-long", "ref-short", {"non_streaming_mode": True}))
        ok = self.run_profile("check", "creator-voice")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("approved by The creator on 2026-01-02", ok.stdout)
        self.assertIn("closest to the speaker", ok.stdout)

    def test_check_names_a_store_that_moved_and_a_config_without_voices(self):
        shutil.move(self.voice.store, self.voice.dir / "moved")
        gone = self.run_profile("check", "creator-voice")
        self.assertEqual(gone.returncode, 1)
        self.assertIn(str(self.voice.home / "profile.json"), gone.stdout)
        self.assertIn("--store DIR", gone.stdout)
        write_json(self.voice.config, {"logo_dirs": ["keep me"]})
        bare = self.run_profile("check", "creator-voice")
        self.assertEqual(bare.returncode, 1)
        self.assertIn("voice_profile.py config creator-voice --write", bare.stdout)

    def test_config_write_adds_the_voice_and_keeps_the_rest(self):
        write_json(self.voice.config, {"logo_dirs": ["keep me"]})
        done = self.run_profile("config", "creator-voice", "--store", self.voice.store, "--write", "--python", sys.executable,
                                "--ckpt", self.voice.ckpt)
        self.assertEqual(done.returncode, 0, done.stderr)
        config = read_json(self.voice.config)
        self.assertEqual(config["logo_dirs"], ["keep me"])
        self.assertEqual(config["tts"]["voices"]["creator-voice"]["engine"], "local")
        self.run_profile("approve", "creator-voice", "--reference", "ref-short", "--why", "it is me")
        self.assertEqual(self.run_profile("check", "creator-voice").returncode, 0)

    def test_disclosure_is_a_description_line_unless_a_platform_says_otherwise(self):
        rules = voice_profile.disclosures({"disclosure": "Narrated with a voice model."})
        self.assertEqual(rules["default"], {"text": "Narrated with a voice model.", "placement": "description"})
        self.voice.write_config(disclosure={"default": {"text": "Voice model."}, "youtube": {"placement": "none"}, "kiosk": {"placement": "screen"}})
        for platform, placement in (("youtube", "none"), ("kiosk", "screen"), ("elsewhere", "description")):
            got = json.loads(self.run_profile("disclosure", "creator-voice", "--platform", platform).stdout)
            self.assertEqual(got, {"text": "Voice model.", "placement": placement})
        with self.assertRaises(SystemExit):
            voice_profile.disclosures({"disclosure": {"tiktok": {"placement": "corner"}}})


if __name__ == "__main__":
    unittest.main()
