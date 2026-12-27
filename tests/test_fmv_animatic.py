"""fmv-cutscene: the animatic builder cuts on the exact frame and names each fault in a shot list.

Run from the editbay root: uv run --with pillow --with uppercut-rawvideo-encoder --with uppercut-contact-sheet python -m unittest tests.test_fmv_animatic -v
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "skills/fmv-cutscene/scripts/fmv_animatic.py"
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG, FFPROBE  # noqa: E402

COLOURS = [(200, 30, 30), (30, 200, 30), (30, 30, 200)]


class Animatic(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        for n, colour in enumerate(COLOURS, 1):
            Image.new("RGB", (320, 240), colour).save(self.dir / f"{n}.png")
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=440:duration=2", str(self.dir / "score.wav")], check=True)
        self.spec = {"fps": 24, "duration": 4.0, "size": [320, 240], "music": "score.wav", "hits": [1.5, 3.4],
                     "shots": [{"id": n, "start": s, "picture": f"{n}.png", "title": "SECRET"} for n, s in ((1, 0), (2, 1.5), (3, 2.75))]}

    def run_tool(self, *extra):
        path = self.dir / "shots.json"
        path.write_text(json.dumps(self.spec), encoding="utf-8")
        return subprocess.run([sys.executable, str(TOOL), str(path), "--out", str(self.dir / "out"), *extra],
                              capture_output=True, text=True, encoding="utf-8")

    def colour_at(self, frame):
        raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(self.dir / "out/animatic.mp4"), "-vf", f"select=eq(n\\,{frame}),scale=1:1",
                              "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        return max(range(3), key=lambda i: raw[i])

    def expect_fault(self, text):
        result = self.run_tool()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(text, result.stderr)
        self.assertFalse((self.dir / "out/animatic.mp4").exists())

    def test_cuts_land_on_the_exact_frame_and_the_film_outlasts_a_short_score(self):
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([self.colour_at(f) for f in (0, 35, 36, 65, 66, 95)], [0, 0, 1, 1, 2, 2])
        lengths = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=duration", "-of", "csv=p=0", str(self.dir / "out/animatic.mp4")],
                                 capture_output=True, text=True, encoding="utf-8", check=True).stdout.split()
        for length in lengths:
            self.assertAlmostEqual(float(length), 4.0, delta=0.05)
        self.assertEqual(len(lengths), 2)
        self.assertIn("hit 1.5 s: on the cut into shot 2", result.stdout)
        self.assertIn("hit 3.4 s: 0.65 s inside shot 3", result.stdout)
        self.assertTrue((self.dir / "out/viewers_01.jpg").exists())

    def test_viewer_sheets_from_a_film_replace_the_drawn_ones(self):
        self.assertEqual(self.run_tool().returncode, 0)
        result = self.run_tool("--film", str(self.dir / "out/animatic.mp4"), "--every", "0.1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(p.name for p in (self.dir / "out").glob("viewers_*")), ["viewers_01.jpg", "viewers_02.jpg"])

    def test_a_cut_that_just_misses_a_hit_fails(self):
        self.spec["shots"][1]["start"] = 1.62
        self.expect_fault("move the cut to 1.5")

    def test_a_shot_too_short_to_read_fails(self):
        self.spec["shots"][2]["start"] = 3.3
        self.expect_fault("shot 3 lasts 0.70 s")

    def test_shots_out_of_order_fail(self):
        self.spec["shots"][2]["start"] = 1.0
        self.expect_fault("shot 2 lasts -0.50 s")

    def test_a_missing_picture_fails(self):
        (self.dir / "2.png").unlink()
        self.expect_fault("shot 2: no picture")

    def test_a_widescreen_picture_in_a_4_3_film_fails(self):
        Image.new("RGB", (320, 180)).save(self.dir / "2.png")
        self.expect_fault("2.png is 320x180")

    def test_the_example_shot_list_passes_its_own_rules(self):
        self.spec = json.loads((ROOT / "skills/fmv-cutscene/assets/shots.json").read_text(encoding="utf-8"))
        del self.spec["music"]
        for shot in self.spec["shots"]:
            picture = self.dir / shot["picture"]
            picture.parent.mkdir(exist_ok=True)
            Image.new("RGB", (320, 240)).save(picture)
        self.spec["size"] = [320, 240]
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
