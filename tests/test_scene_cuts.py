"""Cuts, dissolves and in-picture effects are told apart (tools/scene_cuts.py, tools/reference_report.py)."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG  # noqa: E402

FLASH, DISSOLVE, CUT = 1.0, 2.75, 5.0


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *args], check=True)


class SceneCutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = pathlib.Path(tmp.name)
        cls.clip = cls.dir / "clip.mp4"
        # a two-frame white hit at 1.0 s, a half-second dissolve centred on 2.75 s, a cut at 5.0 s, a steady tone
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=3", "-f", "lavfi", "-i", "mandelbrot=s=320x180:r=30:start_scale=0.8",
               "-f", "lavfi", "-i", "color=c=0x203050:s=320x180:r=30:d=2,drawgrid=w=40:h=30:c=orange", "-f", "lavfi", "-i", "sine=f=220:d=7",
               "-filter_complex", "[0]drawbox=color=white:t=fill:enable='between(n,30,31)'[a];[1]trim=duration=3[m];"
               "[a][m]xfade=duration=0.5:offset=2.5,trim=0:5,setpts=PTS-STARTPTS[x];[x][2]concat=n=2:v=1,format=yuv420p[v]",
               "-map", "[v]", "-map", "3:a", "-t", "7", "-c:v", "libx264", "-crf", "18", "-c:a", "aac", str(cls.clip))

    def cuts(self, clip, *flags):
        out = self.dir / "cuts.json"
        subprocess.run([sys.executable, str(ROOT / "tools/scene_cuts.py"), str(clip), "--threshold", "0.25", "--json", str(out), *flags],
                       check=True, capture_output=True)
        return json.loads(out.read_text(encoding="utf-8"))

    def assertTimes(self, got, want):
        self.assertEqual(len(got), len(want), got)
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w, delta=0.15)

    def test_a_hit_flash_stays_inside_its_shot_on_game_footage(self):
        d = self.cuts(self.clip, "--game-footage")
        self.assertTimes(d["effects"], [FLASH])
        self.assertTimes([c["t"] for c in d["cuts"]], [CUT])
        self.assertTimes([b["t"] for b in d["dissolves"]], [DISSOLVE])
        self.assertEqual(d["stats"]["shots"], 3)

    def test_a_slow_camera_move_is_not_a_dissolve(self):
        pan = self.dir / "pan.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc=s=960x180:r=30:d=6", "-vf", "crop=320:180:x='30*t':y=0,format=yuv420p", str(pan))
        d = self.cuts(pan)
        self.assertEqual((d["dissolves"], d["stats"]["shots"]), ([], 1), d)

    def test_a_fade_through_black_is_named_a_fade(self):
        dip = self.dir / "dip.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=4", "-vf",
               "fade=out:st=1.5:d=0.5:enable='lt(t,2)',fade=in:st=2:d=0.5:enable='gte(t,2)',format=yuv420p", str(dip))
        kinds = {b["kind"] for b in self.cuts(dip)["dissolves"]}
        self.assertEqual(kinds, {"fade"})

    def test_the_report_counts_the_dissolve_and_reads_a_reference_with_no_beat(self):
        out = self.dir / "ref"
        r = subprocess.run([sys.executable, str(ROOT / "tools/reference_report.py"), str(self.clip), "--out", str(out), "--game-footage",
                            "--every", "2"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        m = json.loads((out / "measurements.json").read_text(encoding="utf-8"))
        self.assertEqual((m["shots"], m["cuts"], m["dissolves"], m["effects"]), (3, 1, 1, 1), m)
        self.assertIn("no beat found", (out / "MEASUREMENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
