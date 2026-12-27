"""logo_matte.py: the transparency comes back from renders on flat backgrounds, and renders that do not fit are refused.

Run from the editbay root: python -m unittest tests.test_logo_matte -v"""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
from PIL import Image

TOOL = Path(__file__).resolve().parents[1] / "tools" / "logo_matte.py"


def art(shift=0):
    """An orange disc with a soft edge, half transparent on its right."""
    down, across = np.mgrid[0:200, 0:300]
    alpha = np.clip((70 - np.hypot(across - 150 - shift, down - 100)) / 12, 0, 1) * np.where(across > 170 + shift, 0.5, 1)
    return np.array([230, 120, 40]), alpha[..., None]


class LogoMatte(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def on(self, name, background, shift=0):
        colour, alpha = art(shift)
        Image.fromarray(np.round(colour * alpha + np.array(background) * (1 - alpha)).astype(np.uint8)).save(self.dir / f"{name}.png")
        return self.dir / f"{name}.png"

    def run_tool(self, *args):
        return subprocess.run(["uv", "run", "-q", str(TOOL), str(self.dir / "out.png"), *map(str, args)], capture_output=True, text=True, encoding="utf-8")

    def off(self):
        """How far the written alpha is from the true one, in the worst pixel."""
        with Image.open(self.dir / "out.png") as out:
            return float(np.abs(np.asarray(out)[..., 3] - art()[1][..., 0] * 255).max())

    def test_two_backgrounds_give_the_transparency_back(self):
        r = self.run_tool("--on", self.on("black", (0, 0, 0)), "--on", self.on("white", (255, 255, 255)), "--json", self.dir / "qa/report.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(self.off(), 6)      # --snap moves the last 2 percent to clear or solid
        report = json.loads((self.dir / "qa/report.json").read_text(encoding="utf-8"))
        self.assertEqual([row["bg"] for row in report["recomposite"]], ["#000000", "#ffffff"])
        self.assertLess(report["worst_p99"], 3)

    def test_a_coloured_key_takes_the_background_out(self):
        r = self.run_tool("--key", self.on("blue", (20, 40, 220)))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("key alpha: hue", r.stdout)
        with Image.open(self.dir / "out.png") as out:
            pixels = np.asarray(out)
        self.assertEqual((pixels[0, 0, 3], pixels[100, 130, 3]), (0, 255))

    def test_renders_that_do_not_line_up_or_share_a_background_write_nothing(self):
        black, moved, again = self.on("black", (0, 0, 0)), self.on("moved", (255, 255, 255), shift=9), self.on("again", (0, 0, 0))
        r = self.run_tool("--on", black, "--on", moved)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("misaligned", r.stderr)
        r = self.run_tool("--on", black, "--on", again)
        self.assertIn("backgrounds must differ", r.stderr)
        self.assertFalse((self.dir / "out.png").exists())


if __name__ == "__main__":
    unittest.main()
