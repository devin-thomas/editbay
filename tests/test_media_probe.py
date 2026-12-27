"""media_probe: the conform command it prints, and the checks on a file that arrived or was captured."""
from fractions import Fraction
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

import numpy as np

from cut_media import FFMPEG, ffmpeg, run, streams, tool, video, voice, wav

mp = tool("media_probe")


def pixel(path):
    """The first pixel as a BT.709 player shows it."""
    y, cb, cr = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", str(path), "-frames:v", "1", "-vf",
                                "format=yuv444p,crop=1:1:40:40", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    y, cb, cr = (y - 16) / 219, (cb - 128) / 224, (cr - 128) / 224
    return np.clip([y + 1.5748 * cr, y - 0.1873 * cb - 0.4681 * cr, y + 1.8556 * cb], 0, 1) * 255


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def conform(self, path, *args):
        r = run("media_probe.py", path, "--json", self.dir / "i.json", *args)
        line = next(x for x in r.stdout.splitlines() if x.startswith("conform: "))
        subprocess.run(shlex.split(line[len("conform: "):])[:1] + ["-v", "error", "-y"] + shlex.split(line[len("conform: "):])[1:], check=True)
        return line, path.with_name(path.stem + ".conform.mp4")


class NominalRate(unittest.TestCase):
    def test_rates(self):
        for r, avg, want in (("60/1", "526520/8779", 60), ("60/1", "35/1", 60), ("30/1", "30/1", 30), ("1000/1", "28/1", 30), ("1000/1", "5994/100", Fraction(60000, 1001)),
                             ("90000/1", "5997/100", 60), ("120/1", "5998/100", 60), ("120/1", "120/1", 120),
                             ("24000/1001", "24000/1001", Fraction(24000, 1001)), ("60000/1001", "60000/1001", Fraction(60000, 1001))):
            self.assertEqual(mp.nominal_rate({"r_frame_rate": r, "avg_frame_rate": avg}), want, (r, avg))


class Conform(Files):
    def test_a_60_fps_file_with_dropped_frames_conforms_at_60(self):
        p = self.dir / "phone take.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=60:d=2", "-vf", "select='not(between(n,40,60)+between(n,80,90))'",
               "-fps_mode", "vfr", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", p)
        line, out = self.conform(p)
        self.assertIn(" -r 60 ", line)
        v = streams(out)["streams"][0]
        self.assertEqual((v["r_frame_rate"], v["nb_frames"]), ("60/1", "120"))

    def test_bt601_red_stays_red(self):
        p = self.dir / "red.mp4"
        for tags in ([], ["-colorspace", "smpte170m"]):  # untagged at SD size, and tagged
            ffmpeg("-f", "lavfi", "-i", "color=c=red:s=160x90:r=30:d=0.2", "-vf", "scale=out_color_matrix=bt601,format=yuv444p", *tags,
                   "-c:v", "libx264", "-crf", "1", p)
            _, out = self.conform(p)
            self.assertTrue((abs(pixel(out) - [255, 0, 0]) <= 2).all(), pixel(out))

    def test_an_untagged_file_is_settled_by_a_known_pixel(self):
        p = self.dir / "hd.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=c=red:s=1280x720:r=30:d=0.1", "-vf", "scale=out_color_matrix=bt601,format=yuv420p",
               "-c:v", "libx264", "-crf", "1", p)
        r = run("media_probe.py", p, "--patch", "100,100,ff0000")
        self.assertEqual(r.stdout.splitlines()[-1], "--matrix bt601")
        _, out = self.conform(p, "--matrix", "bt601")
        self.assertTrue((abs(pixel(out) - [255, 0, 0]) <= 2).all(), pixel(out))

    def test_hdr_is_warned_about_and_converted_even_with_a_tag_missing(self):
        for name, tags in (("hlg", ":colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc"), ("half", ":colorprim=bt2020:colormatrix=bt2020nc")):
            p = self.dir / f"{name}.mp4"
            ffmpeg("-f", "lavfi", "-i", "color=c=0x808080:s=160x90:r=30:d=0.2", "-pix_fmt", "yuv420p10le", "-c:v", "libx265", "-x265-params",
                   "log-level=error" + tags, p)
            info = mp.probe(str(p))
            self.assertTrue(any("convert to BT.709" in w for w in info["warnings"]), info["warnings"])
            _, out = self.conform(p)
            self.assertEqual(streams(out)["streams"][0]["color_transfer"], "bt709")


class Arrived(Files):
    def test_a_60_fps_take_that_arrives_at_30_fails(self):
        shot, sent = video(self.dir / "shot.mp4", None, 1, 60), video(self.dir / "sent.mp4", None, 1, 30)
        self.assertEqual(run("media_probe.py", shot, "--expect-fps", 60, "--expect-codec", "h264").returncode, 0)
        r = run("media_probe.py", sent, "--expect-fps", 60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("30.0 fps (30 frames), expected 60", r.stdout)
        self.assertIn("Export Unmodified Original", r.stdout)
        self.assertEqual(run("media_probe.py", shot, "--expect-codec", "hevc").returncode, 1)

    def test_a_take_folder_without_its_camera_file_fails(self):
        video(self.dir / "screen.mp4", None, 1, 30)
        r = run("media_probe.py", self.dir, "--expect-files", "screen.mp4,webcam.mp4")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no webcam.mp4", r.stdout)


    def test_an_empty_folder_and_a_wrong_path_fail_with_the_next_command(self):
        for place, says in ((self.dir, "no video, audio or picture in it"), (self.dir / "nowhere", "no such file or folder")):
            r = run("media_probe.py", place, "--json", self.dir / "i.json")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn(says, r.stderr)
            self.assertRegex(r.stderr, r"then: uv run \S*media_probe\.py")


class Capture(Files):
    CLEAN = "testsrc2=s=320x180:r=30:d=3"

    def capture(self, graph, *args):
        p = self.dir / "c.mp4"
        ffmpeg("-f", "lavfi", "-i", graph, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", p)
        r = run("media_probe.py", p, "--capture", *args)
        return r.returncode, r.stdout

    def test_a_screen_that_rests_is_not_repeated_frames(self):
        code, out = self.capture("color=c=gray:s=320x180:r=30:d=3")
        self.assertEqual(code, 0, out)

    def test_a_clean_take_passes(self):
        code, out = self.capture(self.CLEAN, "--expect-frames", 90)
        self.assertEqual(code, 0, out)

    def test_another_window_at_the_start_is_found_with_its_end(self):
        code, out = self.capture("color=c=orange:s=320x180:r=30:d=1.5[a];testsrc2=s=320x180:r=30:d=2[b];[a][b]concat=n=2")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"another scene until 1\.50 s")

    def test_black_files_and_black_starts_are_found(self):
        self.assertRegex(self.capture("color=c=black:s=320x180:r=30:d=2")[1], "black from start to end")
        self.assertRegex(self.capture("color=c=black:s=320x180:r=30:d=1[a];testsrc2=s=320x180:r=30:d=2[b];[a][b]concat=n=2")[1],
                         r"black until 1\.0\d s")

    def test_repeated_and_missing_frames_are_counted(self):
        code, out = self.capture("testsrc2=s=320x180:r=12:d=3,fps=30", "--expect-frames", 106)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"6\d% of the frames repeat .* recorded at about 12 fps")
        self.assertIn("90 frames, 106 expected (15.1% missing)", out)


if __name__ == "__main__":
    unittest.main()
