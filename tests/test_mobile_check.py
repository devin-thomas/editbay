"""mobile_check.py: text in screen footage must read on a phone, measured as cap height on the 1080x1920 frame.

Run from the editbay root: python3 -m unittest tests.test_mobile_check -v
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


def still(folder: Path, name: str, size: str, lines):
    """One dark page; `lines` are (text, font size, x, y)."""
    font = test_font()
    assert font, "no test font found"
    shutil.copy(font, folder / "font.ttf")
    draw = [f"drawtext=fontfile=font.ttf:text='{text}':fontsize={px}:fontcolor=0xe0e0e0:x={x}:y={y}"
            for text, px, x, y in lines]
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x18181c:s={size}", "-vf",
                    ",".join(draw), "-frames:v", "1", name], cwd=folder, check=True)
    return folder / name


def run_jobs(folder: Path, jobs):
    """{name: (exit code, output)} for {name: [mobile_check args]}, in one process so the models load once."""
    (folder / "jobs.json").write_text(json.dumps([["mobile_check", [str(a) for a in args]] for args in jobs.values()]),
                                      encoding="utf-8")
    r = subprocess.run([UV, "run", "--quiet", str(ROOT / "tests/ocr_jobs.py"), str(folder / "jobs.json"),
                        str(folder / "results.json")], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr
    return dict(zip(jobs, map(tuple, json.loads((folder / "results.json").read_text(encoding="utf-8")))))


@unittest.skipUnless(UV, "uv is not on PATH")
class MobileCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.dir = Path(cls.tmp.name)
        # a desktop grab: 36 px interface text on a 3840 px wide screen
        desk = still(d, "desk.png", "3840x1280", [("Install command", 36, 1500, 600),
                                                  ("Recent activity in this project", 36, 1500, 660)])
        jobs = {"desk": [desk, "--card-width", "1024", "--json", d / "desk.json", "--sheet", d / "sheet.jpg"]}
        render = still(d, "render.png", "1080x1920", [("Install command", 60, 200, 500)])
        jobs["render"] = [render, "--json", d / "render.json"]
        jobs["missing"] = [render, "--about", "Pricing"]
        edge = still(d, "edge.png", "1080x1920", [("Install command", 56, 520, 1000)])
        jobs["edge"] = [edge, "--about", "install command"]
        cls.results = run_jobs(d, jobs)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def report(self, name):
        return json.loads((self.dir / f"{name}.json").read_text(encoding="utf-8"))

    def test_desktop_text_in_a_card_is_small_text(self):
        code, out = self.results["desk"]
        self.assertEqual(code, 1, out)
        self.assertIn("small-text", out)
        (shot,) = self.report("desk")["shots"]
        self.assertLess(shot["cap_px"], 8)
        self.assertTrue((self.dir / "sheet_01.jpg").is_file())

    def test_cap_height_is_measured_within_15_percent(self):
        code, out = self.results["render"]
        self.assertEqual(code, 0, out)
        (shot,) = self.report("render")["shots"]
        self.assertAlmostEqual(shot["cap_px"], 60 * 0.72, delta=6.5)

    def test_narrated_text_that_cannot_be_read_and_text_under_the_buttons_fail(self):
        code, out = self.results["missing"]
        self.assertEqual(code, 1, out)
        self.assertIn("unread", out)
        code, out = self.results["edge"]
        self.assertEqual(code, 1, out)
        self.assertIn("safe-zone", out)

    def test_the_printed_punch_in_makes_the_shot_pass(self):
        code, out = self.results["desk"]
        (shot,) = self.report("desk")["shots"]
        x, y, w, h = shot["punch_in"]
        after = run_jobs(self.dir, {"punched": [self.dir / "desk.png", "--card-width", "1024", "--crop",
                                                f"{x},{y},{w},{h}"]})
        self.assertEqual(after["punched"][0], 0, after["punched"][1])


if __name__ == "__main__":
    unittest.main()
