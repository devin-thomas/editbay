"""leak_check.py: private on-screen text past a cover, by even a few frames, must fail the check.

Run from the editbay root: python3 -m unittest tests.test_leak_check -v
Needs uv (the tool's OCR engine comes from its inline dependencies) and ffmpeg.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG  # noqa: E402

TOOL = ROOT / "tools/leak_check.py"
UV = shutil.which("uv")
FONTS = ("C:/Windows/Fonts/arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
         "/usr/share/fonts/dejavu/DejaVuSans.ttf")


def test_font():
    listed = next((f for f in FONTS if os.path.exists(f)), None)
    if listed or not shutil.which("fc-match"):
        return listed
    return subprocess.run(["fc-match", "-f", "%{file}", "sans"], capture_output=True, text=True,
                          encoding="utf-8").stdout or None


def clip(folder: Path, name: str, overlays, seconds=4.0, cover=None):
    """A 30 fps page with public text; `overlays` are (text, from_s, to_s) lines, `cover` a black (from_s, to_s)."""
    font = test_font()
    assert font, "no test font found"
    shutil.copy(font, folder / "font.ttf")
    draw = ["drawtext=fontfile=font.ttf:text='Public release notes':fontsize=40:fontcolor=black:x=60:y=60"]
    if cover:
        draw.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:enable='between(n,{round(cover[0] * 30)},"
                    f"{round(cover[1] * 30) - 1})'")
    for i, (text, a, b) in enumerate(overlays):
        (folder / f"t{i}.txt").write_text(text, encoding="utf-8")
        draw.append(f"drawtext=fontfile=font.ttf:textfile=t{i}.txt:expansion=none:fontsize=30:fontcolor=black:x=60:"
                    f"y={150 + 60 * i}:box=1:boxcolor=white:boxborderw=8:enable='between(n,{round(a * 30)},"
                    f"{round(b * 30) - 1})'")
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=0xf4f4f4:s=640x360:r=30:d={seconds}", "-vf", ",".join(draw), "-pix_fmt", "yuv420p",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", name], cwd=folder, check=True)
    return folder / name


def run_jobs(folder: Path, jobs):
    """{name: (exit code, output)} for {name: [leak_check args]}, all in one process so the models load once."""
    (folder / "jobs.json").write_text(json.dumps([["leak_check", [str(a) for a in args]] for args in jobs.values()]),
                                      encoding="utf-8")
    r = subprocess.run([UV, "run", "--quiet", str(ROOT / "tests/ocr_jobs.py"), str(folder / "jobs.json"),
                        str(folder / "results.json")], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr
    return dict(zip(jobs, map(tuple, json.loads((folder / "results.json").read_text(encoding="utf-8")))))


# Joined here, so a scan of this repository for real addresses does not stop on made-up ones.
BUILT_IN = (("loop", "http://127.0.0.1:8080/app"), ("lan", "ssh admin 192" ".168.1.42"),
            ("tailnet", "buildbox.tail4f2a.ts" ".net"), ("mail", "jane.doe" "@gmail.com"))


@unittest.skipUnless(UV, "uv is not on PATH")
class LeakCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.dir = Path(cls.tmp.name)
        patterns = d / "patterns.txt"
        patterns.write_text("# the guide page's own words\nRun of show\n"
                            "[\\w.+-]+@(?!example\\.com)[\\w-]+\\.\\w+\n", encoding="utf-8")
        rules = ["--patterns", patterns]
        jobs = {}
        jobs["clean"] = [clip(d, "clean.mp4", [], seconds=1.0), *rules]
        # the cover ends at frame 57 (1.900 s); the private page shows for 3 frames after it, between two samples
        jobs["leak"] = [clip(d, "leak.mp4", [("Run of show: segment 4", 1.9, 2.0)], seconds=3.0, cover=(1.0, 1.9)),
                        *rules, "--windows", "1.0:1.9", "--json", d / "leak.json"]
        # frames 31-33: between the samples at 1.000 and 1.250 s and at no window edge
        jobs["flash"] = [clip(d, "flash.mp4", [("localhost:5173/admin", 31 / 30, 34 / 30)], seconds=2.0),
                         "--json", d / "flash.json"]
        for name, text in BUILT_IN:
            jobs[name] = [clip(d, f"{name}.mp4", [(text, 0.0, 1.0)], seconds=0.4), *rules]
        # one small line on an otherwise empty 1920x1080 page: read whole, the engine finds nothing there
        font = d / "font.ttf"
        assert font.exists()
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x18181c:s=1920x1080",
                        "-vf", "drawtext=fontfile=font.ttf:text='open localhost':fontsize=18:fontcolor=0xe0e0e0:"
                        "x=1500:y=900", "-frames:v", "1", "sparse.png"], cwd=d, check=True)
        jobs["sparse"] = [d / "sparse.png"]
        jobs["public"] = [clip(d, "public.mp4", [("demo@example.com 8.8.8.8 v10.0.26300", 0.0, 1.0)], seconds=0.4),
                          *rules]
        whole = clip(d, "whole.mp4", [], seconds=2.0)
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(whole), "-c", "copy", "-movflags",
                        "+faststart", str(d / "fast.mp4")], check=True)
        data = (d / "fast.mp4").read_bytes()
        (d / "cut.mp4").write_bytes(data[: int(len(data) * 0.6)])
        jobs["truncated"] = [d / "cut.mp4"]
        cls.patterns = patterns
        cls.results = run_jobs(d, jobs)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def report(self, name):
        return json.loads((self.dir / f"{name}.json").read_text(encoding="utf-8"))

    def test_clean_program_passes(self):
        code, out = self.results["clean"]
        self.assertEqual(code, 0, out)

    def test_three_frames_after_a_cover_fail_with_the_time_and_the_window(self):
        code, out = self.results["leak"]
        self.assertEqual(code, 1, out)
        report = self.report("leak")
        (hit,) = report["leaks"]
        self.assertEqual((hit["first"], hit["end"], hit["frames"]), (1.9, 2.0, 3))
        self.assertEqual(report["covers"], [[1.4, 2.5]])
        self.assertIn("1.900-2.000 s", out)
        self.assertIn("1.400:2.500", out)

    def test_every_frame_at_the_window_edges_is_read_and_a_sample_elsewhere(self):
        # 0.6 s each side of 1.0 and 1.9 is frames 12 to 75 (64 frames); the rest of the 90 frames is sampled
        report = self.report("leak")
        self.assertGreaterEqual(report["frames_read"], 64)
        self.assertLess(report["frames_read"], 75)

    def test_a_flash_between_samples_is_found_without_windows(self):
        code, out = self.results["flash"]
        self.assertEqual(code, 1, out)
        (hit,) = self.report("flash")["leaks"]
        self.assertEqual((hit["pattern"], hit["frames"]), ("localhost", 3))

    def test_built_in_patterns_and_email_rule(self):
        for name, text in BUILT_IN:
            with self.subTest(text):
                code, out = self.results[name]
                self.assertEqual(code, 1, out)
        code, out = self.results["public"]
        self.assertEqual(code, 0, out)

    def test_the_printed_cover_command_fixes_the_leak(self):
        code, out = self.results["leak"]
        subprocess.run(self.report("leak")["cover_command"], check=True, capture_output=True)
        after = run_jobs(self.dir, {"covered": [self.dir / "leak.covered.mp4", "--patterns", self.patterns,
                                                "--windows", "1.0:2.5"]})
        self.assertEqual(after["covered"][0], 0, after["covered"][1])

    def test_one_small_line_on_an_empty_large_frame_is_read(self):
        code, out = self.results["sparse"]
        self.assertEqual(code, 1, out)
        self.assertIn("localhost", out)

    def test_a_truncated_file_fails(self):
        code, out = self.results["truncated"]
        self.assertEqual(code, 1, out)
        self.assertIn("Render it again", out)


if __name__ == "__main__":
    unittest.main()
