"""beat_grid.py events: a sound on each picture event, in place.

Run from the editbay root: python -m unittest tests.test_event_sync -v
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
from ffpin import FFMPEG  # noqa: E402

def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


class Events(unittest.TestCase):
    HITS = (1.0, 2.5, 4.0)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.events = self.dir / "events.json"
        self.events.write_text(json.dumps([{"t": t, "id": f"hit{i}"} for i, t in enumerate(self.HITS, 1)]),
                               encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, hits):
        """A quiet tone with a noise hit at each given time."""
        bursts = "+".join(f"0.8*(random(0)*2-1)*exp(-(t-{h})/0.05)*gte(t,{h})*lt(t,{h}+0.3)" for h in hits)
        path = self.dir / "mix.wav"
        ffmpeg("-f", "lavfi", "-i", f"aevalsrc='0.02*sin(2*PI*220*t)+{bursts}':s=48000:d=6", path)
        return subprocess.run([sys.executable, str(ROOT / "tools/beat_grid.py"), "events", str(path), "--events",
                               str(self.events)], capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_hits_on_their_events_pass(self):
        r = self.check(self.HITS)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.count("OK"), 3, r.stdout)

    def test_a_hit_three_frames_late_fails_and_is_named(self):
        r = self.check((1.0, 2.55, 4.0))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"event hit2 at 2\.500 s: .*FAIL")
        self.assertRegex(r.stdout, r"\+(4[5-9]|5[0-5]) ms")

    def test_an_event_with_no_sound_fails_and_names_the_nearest(self):
        r = self.check((1.0, 2.5, 2.0))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"event hit3 at 4\.000 s: .*nearest is at 2\.[45]")


if __name__ == "__main__":
    unittest.main()
