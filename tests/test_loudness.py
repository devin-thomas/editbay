"""loudness.py: hits the target on peaky speech, reports the mode, trims audio to the picture.

Run from the editbay root: python -m unittest tests.test_loudness -v
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG, FFPROBE  # noqa: E402

TOOL = ROOT / "tools/loudness.py"


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def run(*args):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def peaky_speech(path, seconds=12):
    """Syllable-shaped harmonic bursts with pauses, plus a sharp 2 ms plosive every 0.7 s: a high crest factor, so a
    plain gain to -14 LUFS would put the peaks far over the ceiling."""
    voice = "+".join(f"sin(2*PI*{140 * k}*t)/{k}" for k in range(1, 9))
    body = f"0.1*({voice})*pow(sin(PI*mod(t,0.22)/0.22),2)*lt(mod(t,2.1),1.6)"
    click = "0.95*exp(-mod(t,0.7)/0.0004)*cos(2*PI*2500*mod(t,0.7))*lt(mod(t,0.7),0.002)"
    ffmpeg("-f", "lavfi", "-i", f"aevalsrc='{body}+{click}':s=48000:d={seconds}", "-c:a", "pcm_s24le", path)


def stream_seconds(path, kind):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", kind, "-show_entries", "stream=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, encoding="utf-8").stdout
    return float(out.split()[0])


class Normalize(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def normalize(self, src, out, *extra):
        report = self.dir / "r.json"
        r = run(src, "--normalize", out, "--target", -14, "--tp", -1.0, "--json", report, *extra)
        return r, json.loads(report.read_text(encoding="utf-8"))[0]

    def test_peaky_speech_lands_on_target_in_aac_using_dynamic_mode(self):
        src = self.dir / "voice.wav"
        peaky_speech(src)
        r, res = self.normalize(src, self.dir / "out.m4a")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertAlmostEqual(res["integrated_lufs"], -14.0, delta=0.6)
        self.assertLessEqual(res["true_peak_dbtp"], -1.0)
        self.assertEqual(res["mode"], "dynamic")
        self.assertIn("dynamic", r.stdout)

    def test_material_with_headroom_stays_linear(self):
        src = self.dir / "tone.wav"
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=8", src)
        r, res = self.normalize(src, self.dir / "out.wav")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(res["mode"], "linear")
        self.assertAlmostEqual(res["integrated_lufs"], -14.0, delta=0.5)

    def test_linear_only_changes_gain_alone_and_reports_the_miss(self):
        src = self.dir / "voice.wav"
        peaky_speech(src)
        r, res = self.normalize(src, self.dir / "out.wav", "--linear-only")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(res["mode"], "linear")
        self.assertLess(res["integrated_lufs"], -15.0)
        self.assertLessEqual(res["true_peak_dbtp"], -1.0)

    def test_audio_longer_than_the_picture_is_trimmed_to_it(self):
        src = self.dir / "render.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=c=black:s=64x64:r=60:d=4", "-f", "lavfi", "-i",
               "sine=frequency=300:sample_rate=48000:duration=4.2", "-c:v", "mpeg4", "-c:a", "aac", src)
        self.assertGreater(stream_seconds(src, "a:0") - stream_seconds(src, "v:0"), 0.15)
        out = self.dir / "master.mp4"
        r, _ = self.normalize(src, out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertAlmostEqual(stream_seconds(out, "a:0"), stream_seconds(out, "v:0"), delta=0.03)


if __name__ == "__main__":
    unittest.main()
