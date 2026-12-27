"""beat_grid detect and track_map: the true tempo and half-time reads.

Run from the editbay root: python -m unittest tests.test_tempo -v
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG  # noqa: E402


def tool(name, *args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / name), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def synth(path, expr, seconds):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc='{expr}':s=44100:d={seconds}", "-c:a", "pcm_s16le", str(path)], check=True)


def hit(t0, level, decay=0.012):
    """A noise hit every time `t0` (an expression in seconds since the last one) restarts."""
    return f"{level}*(random(0)*2-1)*exp(-({t0})/{decay})*lt({t0},0.08)"


def clicks(bpm, start=0.25, level=0.8, t="t"):
    period = 60.0 / bpm
    return hit(f"mod({t}+{period - start:.6f},{period:.6f})", level)


class Tempo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def json(self, name):
        return json.loads((self.dir / name).read_text(encoding="utf-8"))

    def test_detect_returns_the_true_tempo_not_a_bin(self):
        synth(self.dir / "a.wav", clicks(142.01), 40)
        r = tool("beat_grid.py", "detect", self.dir / "a.wav", "--json", self.dir / "a.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = self.json("a.json")
        self.assertAlmostEqual(res["tempo"], 142.01, delta=0.05)
        period = 60.0 / 142.01
        off = [((b["t"] - 0.25 + period / 2) % period) - period / 2 for b in res["beats"]]
        self.assertLess(max(map(abs, off)), 0.02, "a beat drifted off the true grid")

    def test_track_map_reads_half_time_material_at_the_full_tempo(self):
        beat = 60.0 / 142.0
        strong = hit(f"mod(t,{2 * beat:.6f})", 0.9)                  # every other beat: the half-time reading
        weak = hit(f"mod(t+{beat:.6f},{2 * beat:.6f})", 0.015)         # the beats between
        synth(self.dir / "h.wav", f"{strong}+{weak}", 40)
        r = tool("track_map.py", self.dir / "h.wav", "--out", self.dir / "h.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertAlmostEqual(self.json("h.json")["bpm"], 142.0, delta=0.3)
        self.assertIn("half-time", r.stdout)

    def test_track_map_keeps_a_slow_song_with_nothing_between_the_beats(self):
        synth(self.dir / "s.wav", clicks(70), 40)
        r = tool("track_map.py", self.dir / "s.wav", "--out", self.dir / "s.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertAlmostEqual(self.json("s.json")["bpm"], 70.0, delta=0.1)


if __name__ == "__main__":
    unittest.main()
