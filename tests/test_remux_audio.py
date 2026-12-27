"""remux_audio.py: every frame of the render stays, the audio is exactly as long as the picture, and --master lands on target."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG, FFPROBE  # noqa: E402
import remux_audio  # noqa: E402

# Bursts with a high crest: about -24 LUFS with peaks near -5 dBTP, so -14 needs more than plain gain.
SPEECHLIKE = "aevalsrc='0.5*sin(2*PI*180*t)*exp(-14*mod(t,0.31))*(0.4+0.6*gt(sin(2*PI*0.7*t),0))':s=48000"


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def probe(path, stream):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", stream, "-count_packets", "-show_entries",
                          "stream=nb_read_packets,duration", "-of", "json", str(path)], capture_output=True, text=True, check=True, encoding="utf-8").stdout
    s = json.loads(out)["streams"][0]
    return int(s["nb_read_packets"]), float(s["duration"])


class RemuxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.held = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.held.name)
        ffmpeg("-f", "lavfi", "-i", "testsrc=s=64x36:r=60:d=3", "-pix_fmt", "yuv420p", cls.dir / "render.mp4")
        # -24 LUFS or so, and 67 ms longer than its picture
        ffmpeg("-f", "lavfi", "-i", "testsrc=s=64x36:r=60:d=6", "-f", "lavfi", "-i", f"{SPEECHLIKE}:d=6.067", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-ac", "2", cls.dir / "quiet.mp4")

    @classmethod
    def tearDownClass(cls):
        cls.held.cleanup()

    def tool(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "tools/remux_audio.py"), *map(str, args)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def mix(self, seconds, name="mix.wav"):
        ffmpeg("-f", "lavfi", "-i", f"sine=f=440:r=48000:d={seconds}", "-af", "volume=-6dB", self.dir / name)
        return self.dir / name

    def test_a_mix_shorter_than_the_picture_keeps_every_frame(self):
        done = self.tool(self.dir / "render.mp4", self.mix(2.9), "--out", self.dir / "a.mp4")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(probe(self.dir / "a.mp4", "v:0")[0], 180)
        self.assertAlmostEqual(probe(self.dir / "a.mp4", "a:0")[1], 3.0, delta=0.001)
        self.assertIn("0.100 s of silence", done.stdout)

    def test_a_mix_longer_than_the_picture_ends_with_it(self):
        done = self.tool(self.dir / "render.mp4", self.mix(3.4), "--out", self.dir / "b.mp4")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(probe(self.dir / "b.mp4", "v:0")[0], 180)
        self.assertAlmostEqual(probe(self.dir / "b.mp4", "a:0")[1], 3.0, delta=0.001)

    def test_lost_frames_fail(self):
        def drops_frames(render, *_):
            ffmpeg("-i", render, "-i", self.mix(3), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-frames:v", "170", self.dir / "c.mp4")
        argv = ["remux_audio.py", str(self.dir / "render.mp4"), str(self.mix(2.9)), "--out", str(self.dir / "c.mp4")]
        said = io.StringIO()
        with mock.patch.object(remux_audio, "encode", drops_frames), mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(said):
            self.assertEqual(remux_audio.main(), 1)
        self.assertIn("170 frames, the render has 180", said.getvalue())

    def test_master_reaches_the_target_in_one_run(self):
        before = remux_audio.measure(str(self.dir / "quiet.mp4"))
        self.assertLess(before.integrated, -21)
        done = self.tool(self.dir / "quiet.mp4", "--master", "--target", "-14", "--out", self.dir / "m.mp4")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        after = remux_audio.measure(str(self.dir / "m.mp4"))
        self.assertAlmostEqual(after.integrated, -14, delta=0.5)
        self.assertLessEqual(after.true_peak, -1.0)
        frames, picture = probe(self.dir / "m.mp4", "v:0")
        self.assertEqual(frames, 360)
        self.assertLessEqual(probe(self.dir / "m.mp4", "a:0")[1], picture + 0.001)

    def test_a_missed_target_names_the_command_that_reaches_it(self):
        done = self.tool(self.dir / "render.mp4", self.mix(3), "--target", "-14", "--out", self.dir / "d.mp4")
        self.assertEqual(done.returncode, 1)
        self.assertIn("--master", done.stdout)

    def test_a_render_older_than_its_project_is_rendered_again_first(self):
        record = self.dir / "render.mp4.render.json"
        record.write_text("{}", encoding="utf-8")
        self.addCleanup(record.unlink)
        argv = ["remux_audio.py", str(self.dir / "render.mp4"), str(self.mix(3)), "--out", str(self.dir / "e.mp4")]
        with mock.patch("hf_render.refresh", return_value=4) as refresh, mock.patch.object(sys, "argv", argv):
            self.assertEqual(remux_audio.main(), 4)
        refresh.assert_called_once_with(str(self.dir / "render.mp4"), need_pin=False)


if __name__ == "__main__":
    unittest.main()
