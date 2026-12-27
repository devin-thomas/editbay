"""echo_tail.py: by default the song is faded into its stop and nothing is added to it.

Run from the editbay root: python -m unittest tests.test_echo_tail -v
"""

from __future__ import annotations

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


class Ending(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "aevalsrc='0.4*sin(2*PI*220*t)':s=48000:d=10", "-c:a", "pcm_s24le", str(self.dir / "song.wav")],
                       check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def bed(self, *args):
        out = self.dir / "bed.wav"
        r = subprocess.run([sys.executable, str(ROOT / "tools/echo_tail.py"), str(self.dir / "song.wav"), "--out",
                            str(out), "--stop", "6", "--duration", "9", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return sf.read(out, always_2d=True)

    def test_the_default_ending_is_a_plain_fade_with_nothing_after(self):
        y, sr = self.bed()
        song, _ = sf.read(self.dir / "song.wav", always_2d=True)
        self.assertEqual(float(np.abs(y[6 * sr:]).max()), 0.0)
        np.testing.assert_allclose(y[:int(4.6 * sr), 0], song[:int(4.6 * sr), 0], atol=1e-5)

    def test_an_echo_is_there_only_when_asked_for(self):
        y, sr = self.bed("--echo", "--bpm", "120")
        self.assertGreater(float(np.abs(y[int(6.2 * sr):]).max()), 0.01)


if __name__ == "__main__":
    unittest.main()
