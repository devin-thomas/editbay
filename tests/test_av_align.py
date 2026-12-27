"""av_align and speech: the commands over the uppercut-av-align package, on a pair with a known shift."""
from pathlib import Path
import tempfile
import unittest

import numpy as np

from cut_media import SR, frame_numbers, run, video, wav


def talk(seconds):
    """Syllables of tone and noise at uneven times, like speech."""
    rng = np.random.default_rng(3)
    x, t = rng.normal(0, 0.0005, int(seconds * SR)), 0.3
    while t < seconds - 0.5:
        n, i, hz = int(rng.uniform(0.08, 0.35) * SR), int(t * SR), rng.uniform(150, 900)
        x[i:i + n] += 0.2 * np.hanning(n) * (np.sin(2 * np.pi * hz * np.arange(n) / SR) + 0.3 * rng.normal(0, 1, n))
        t += n / SR + rng.uniform(0.02, 0.4)
    return x


class Align(unittest.TestCase):
    def test_a_mic_is_put_under_the_picture_and_the_missing_stretch_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            d, x = Path(d), talk(16)
            mic = wav(d / "mic.wav", x)
            late = np.r_[np.zeros(int(1.5 * SR)), x][:len(x)]
            camera = video(d / "cam.mov", wav(d / "room.wav", late * 0.3), 10, 30)
            r = run("av_align.py", camera, mic, "--out", d / "synced.mov")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertRegex(r.stdout, r"one offset: offset \+1\.(499|500|501)")
            self.assertIn("NO PICTURE for 8.50-16.00 s", r.stdout)
            self.assertEqual(frame_numbers(d / "synced.mov"), frame_numbers(camera))
            self.assertEqual(run("av_align.py", camera, wav(d / "other.wav", talk(9)[::-1])).returncode, 1)
            self.assertRegex(run("speech.py", camera).stdout, r"(?m)^\d+\.\d\d-\d+\.\d\d$")


if __name__ == "__main__":
    unittest.main()
