"""beat_grid.py align and cuts: chance baselines, mechanical cuts, and cut lists from weighted hits.

Run from the editbay root: python -m unittest tests.test_cut_rhythm -v
"""

from __future__ import annotations

import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BEAT = 0.6   # 100 BPM


def tool(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools/beat_grid.py"), *map(str, args)], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


class Rhythm(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.beats = self.write("beats.json", {"beats": [round(i * BEAT, 4) for i in range(400)]})
        # a hit on every beat; the first beat of each bar weighs most, the second and fourth are weak
        weights = (2.0, 0.3, 1.2, 0.3)
        self.hits = self.write("hits.json", {"bar": 4 * BEAT, "hits": [
            {"t": round(i * BEAT, 4), "w": weights[i % 4], "kinds": ["kick"]} for i in range(200)]})

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def cuts(self, times):
        return self.write("cuts.json", {"cuts": [{"t": round(t, 4)} for t in times]})

    def test_random_cuts_read_as_chance(self):
        rng = random.Random(3)
        r = tool("align", "--cuts", self.cuts(sorted(rng.uniform(1, 200) for _ in range(50))), "--beats", self.beats,
                 "--half", "--tolerance-ms", 66)
        self.assertEqual(r.returncode, 1)
        self.assertIn("AT CHANCE", r.stdout)

    def test_cuts_on_the_beat_read_above_chance(self):
        rng = random.Random(3)
        beats = sorted(rng.sample(range(1, 300), 30))
        r = tool("align", "--cuts", self.cuts(b * BEAT for b in beats), "--beats", self.beats)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("above chance", r.stdout)

    def test_a_cut_every_four_beats_fails_as_mechanical(self):
        r = tool("align", "--cuts", self.cuts(4 * BEAT * i for i in range(1, 13)), "--beats", self.beats)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("mechanical", r.stdout)
        self.assertIn("12/12 cuts within", r.stdout)

    def test_planned_cuts_sit_on_strong_hits_and_vary(self):
        out = self.dir / "plan.json"
        r = tool("cuts", "--hits", self.hits, "--window", "0:48", "--shot", "0.8:1.8:3.6", "--json", out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cuts = [c["t"] for c in json.loads(out.read_text(encoding="utf-8"))["cuts"]]
        self.assertGreater(len(cuts), 10)
        for t in cuts:
            self.assertEqual(round(t / BEAT) % 2, 0, f"cut at {t} is on a weak beat")
            self.assertAlmostEqual(t, round(t / BEAT) * BEAT, delta=1 / 60)
        r = tool("align", "--cuts", out, "--hits", self.hits)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_a_cut_on_a_weak_hit_is_a_miss_against_the_hits(self):
        r = tool("align", "--cuts", self.cuts([BEAT, 5 * BEAT, 9 * BEAT]), "--hits", self.hits)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("0/3 cuts on a hit", r.stdout)


if __name__ == "__main__":
    unittest.main()
