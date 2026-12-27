import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from media_delivery import FFMPEG, ffmpeg, run, size_of


def centre_luma(video, t):
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1", "-vf",
                          "crop=4:4:(iw-4)/2:(ih-4)/2", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return sum(raw) / len(raw)


class Reframe(unittest.TestCase):
    """Two shots with the subject (a white block) on the left, then on the right."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.src = self.dir / "wide.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=black:size=320x180:rate=30:duration=2", "-vf",
               "drawbox=x=16:y=60:w=48:h=60:color=white:t=fill:enable='lt(t\\,1)',"
               "drawbox=x=240:y=60:w=48:h=60:color=white:t=fill:enable='gte(t\\,1)'",
               "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", self.src)
        self.faces = self.dir / "faces.json"
        self.faces.write_text(json.dumps({"samples": [
            {"t": 0.5, "faces": [[0.05, 0.33, 0.2, 0.67, 1]]}, {"t": 1.5, "faces": [[0.75, 0.33, 0.9, 0.67, 1]]}]}),
            encoding="utf-8")
        self.cuts = self.dir / "cuts.json"
        self.cuts.write_text(json.dumps({"cuts": [1.0]}), encoding="utf-8")
        self.out = self.dir / "tall.mp4"

    def reframe(self, *args):
        return run("reframe.py", self.src, "--size", "108x192", "-o", self.out, "--faces", self.faces,
                   "--cuts", self.cuts, *args)

    def test_each_shot_is_framed_on_its_own_subject(self):
        r = self.reframe()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(size_of(self.out), (108, 192))
        self.assertGreater(centre_luma(self.out, 0.5), 200)
        self.assertGreater(centre_luma(self.out, 1.5), 200)
        self.assertGreater(centre_luma(self.out, 1.0), 200, "the window moves on the cut frame itself")

    def test_a_shot_override_that_loses_the_face_is_named_with_the_range_that_keeps_it(self):
        shots = self.dir / "shots.json"
        shots.write_text(json.dumps([{"at": 1.2, "x": 0.2}]), encoding="utf-8")
        r = self.reframe("--shots", shots)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("shot 2", r.stdout)
        self.assertIn("set x between", r.stdout)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
