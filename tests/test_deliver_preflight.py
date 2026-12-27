import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from media_delivery import bursts, clip, loudness_of, run, size_of


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Preflight(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def config(self, **profiles):
        path = self.dir / "editbay.json"
        path.write_text(json.dumps({"delivery_profiles": profiles}), encoding="utf-8")
        return path

    def preflight(self, src, *args):
        return run("deliver.py", "--preflight", src, *args, cwd=self.dir)

    def test_a_quiet_file_is_named_and_corrected_beside_the_original(self):
        src = bursts(self.dir / "short.mp4", size="180x320")
        before = sha(src)
        r = self.preflight(src)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("quiet: ", r.stdout)
        self.assertIn("target -14", r.stdout)
        self.assertIn("no music bed", r.stdout)
        fixed = self.dir / "short.corrected.mp4"
        self.assertIn(str(fixed.resolve()), r.stdout)
        self.assertAlmostEqual(loudness_of(fixed), -14, delta=1.0)
        self.assertEqual(sha(src), before)

    def test_a_mastered_file_goes_straight_through(self):
        src = clip(self.dir / "ok.mp4", volume_db=7)
        r = self.preflight(src)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("quiet", r.stdout)
        self.assertNotIn("no music bed", r.stdout)
        self.assertFalse((self.dir / "ok.corrected.mp4").exists())

    def test_a_tone_under_the_pauses_counts_as_a_bed(self):
        src = bursts(self.dir / "bed.mp4", volume_db=2, bed=True)
        r = self.preflight(src)
        self.assertNotIn("no music bed", r.stdout)

    def test_a_small_slow_heavy_file_is_brought_to_the_profile(self):
        src = clip(self.dir / "s.mp4", size="320x180", fps=24, volume_db=7)
        cfg = self.config(youtube={"width": 640, "height": 360, "fps": 30, "target_lufs": -14, "max_mb": 0.15})
        r = self.preflight(src, "--config", cfg)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        fixed = self.dir / "s.corrected.mp4"
        self.assertEqual(size_of(fixed), (640, 360))
        self.assertLessEqual(fixed.stat().st_size, 150_000)
        self.assertIn("24 fps", r.stdout)

    def test_length_and_shape_faults_come_with_the_command_that_fixes_them(self):
        src = clip(self.dir / "long.mp4", volume_db=7, seconds=2)
        cfg = self.config(shorts={"width": 1080, "height": 1920, "max_seconds": 1})
        r = self.preflight(src, "--config", cfg, "--profile", "shorts")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("2.0 s, limit 1 s", r.stdout)
        self.assertIn("-t 1 -c copy", r.stdout)
        self.assertIn("320x180, profile shorts is 1080x1920", r.stdout)
        self.assertIn("reframe.py", r.stdout)


if __name__ == "__main__":
    unittest.main()
