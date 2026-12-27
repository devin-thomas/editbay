"""sim_take.py cfr and check: a constant-rate take, and a gate for stutter, wrong scene, empty and frozen takes.

Run from the editbay root: python3 -m unittest tests.test_take_check -v
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG, FFPROBE  # noqa: E402

TOOL = ROOT / "tools/sim_take.py"


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def tool(*args):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def frame_count(path):
    r = subprocess.run([FFPROBE, "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", str(path)], capture_output=True, text=True,
                       check=True, encoding="utf-8")
    return int(r.stdout.strip())


class TakeCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = d = Path(cls.tmp.name)
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x960", "-frames:v", "1", d / "page.png")
        ffmpeg("-f", "lavfi", "-i", "smptebars=size=320x640", "-frames:v", "1", d / "other.png")
        # the page holds 0.5 s, scrolls during 0.5-1.5 s, holds again; only the scroll expression differs
        for name, y in (("smooth", "clip(n-30,0,60)*5"), ("stepped", "floor(clip(n-30,0,60)/12)*60"),
                        ("thirty", "floor(clip(n-30,0,60)/2)*10"), ("jump", "if(lt(n,60),0,300)")):
            ffmpeg("-loop", "1", "-framerate", "60", "-i", d / "page.png", "-vf", f"crop=320:640:0:'{y}'", "-t", "2",
                   "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", d / f"{name}.mp4")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_one_dense_scroll_passes(self):
        r = tool("check", self.dir / "smooth.mp4", "--motion", "0.4:1.7", "--size", "320x640", "--seconds", "2",
                 "--fps", "60")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_stop_start_steps_half_rate_and_a_hard_jump_fail(self):
        for name, fault in (("stepped", "stutter"), ("thirty", "stutter"), ("jump", "jump")):
            with self.subTest(name):
                r = tool("check", self.dir / f"{name}.mp4", "--motion", "0.4:1.7")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(fault, r.stdout)

    def test_wrong_scene_size_length_blank_frozen_and_empty_fail(self):
        d = self.dir
        ffmpeg("-f", "lavfi", "-i", "color=black:s=320x640:r=60:d=1", "-pix_fmt", "yuv420p", d / "black.mp4")
        (d / "empty.mov").write_bytes(b"")
        smooth = d / "smooth.mp4"
        cases = (("wrong scene", [smooth, "--scene", d / "other.png", "--at", "0.1"]),
                 ("size", [smooth, "--size", "640x1280"]),
                 ("frames", [smooth, "--seconds", "10", "--fps", "60"]),
                 ("blank", [d / "black.mp4"]),
                 ("frozen", [smooth, "--max-hold", "0.4"]),
                 ("empty", [d / "empty.mov"]))
        for fault, args in cases:
            with self.subTest(fault):
                r = tool("check", *args)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(fault, r.stdout)
        ffmpeg("-ss", "0.1", "-i", smooth, "-frames:v", "1", d / "right.png")
        r = tool("check", smooth, "--scene", d / "right.png", "--at", "0.1", "--max-hold", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_variable_rate_take_becomes_exactly_seconds_times_fps(self):
        d = self.dir
        # three frames, at 0, 0.5 and 1.5 s, the way a simulator records only screen changes
        ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x120:rate=60:duration=2", "-vf",
               "select='eq(n,0)+eq(n,30)+eq(n,90)'", "-fps_mode", "vfr", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               d / "sparse.mov")
        self.assertEqual(frame_count(d / "sparse.mov"), 3)
        r = tool("cfr", d / "sparse.mov", "--seconds", "10", "--fps", "60", "--out", d / "cfr.mp4")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(frame_count(d / "cfr.mp4"), 600)

    def test_only_a_public_address_may_be_recorded(self):
        for url in ("http://localhost:3000", "http://127.0.0.1/app", "https://[::1]:8443", "http://192" ".168.1.20",
                    "http://100" ".101.102.103", "http://buildbox:8080", "https://box.tail1234.ts" ".net", "file:///tmp/x"):
            with self.subTest(url):
                self.assertEqual(tool("public-url", url).returncode, 1)
        r = tool("public-url", "https://example.com/pricing")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
