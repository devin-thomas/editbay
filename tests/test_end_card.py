"""The canonical end card (tools/end_card.py): laid on after the render and proven on the last frame's pixels."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import end_card
from ffpin import FFMPEG


class EndCardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.ffmpeg("-f", "lavfi", "-i", "testsrc=s=180x320:r=30:d=3", "-f", "lavfi", "-i", "sine=440:d=3.2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", self.dir / "render.mp4")  # the audio runs 0.2 s past the picture
        for name, colour in (("card", "0x102040"), ("other", "0x802020")):
            self.ffmpeg("-f", "lavfi", "-i", f"color={colour}:s=360x640,drawbox=60:200:240:80:white:fill", "-frames:v", "1", self.dir / f"{name}.png")

    def ffmpeg(self, *args):
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)

    def run_tool(self, *args):
        r = subprocess.run([sys.executable, str(TOOLS / "end_card.py"), *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertNotIn("Traceback", r.stderr)
        self.out = r.stdout + r.stderr
        return r.returncode

    def audio(self, path):
        return subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a", "-c", "copy", "-f", "md5", "-"], capture_output=True).stdout

    def test_a_render_gets_the_card_and_keeps_its_audio_and_length(self):
        card, done = self.dir / "card.png", self.dir / "done.mp4"
        self.assertEqual(self.run_tool("--check", self.dir / "render.mp4", "--card", card), 1)
        self.assertEqual(self.run_tool(self.dir / "render.mp4", done, "--card", card, "--seconds", 1), 0, self.out)
        self.assertEqual(self.run_tool("--check", done, "--card", card), 0, self.out)
        self.assertEqual(self.audio(done), self.audio(self.dir / "render.mp4"))
        self.assertAlmostEqual(end_card.probe(str(done))["seconds"], 3.0, places=2)

    def test_another_card_fails(self):
        self.run_tool(self.dir / "render.mp4", self.dir / "done.mp4", "--card", self.dir / "other.png", "--seconds", 1)
        self.assertEqual(self.run_tool("--check", self.dir / "done.mp4", "--card", self.dir / "card.png"), 1)
        self.assertIn("FAIL end card", self.out)

    def test_a_bare_last_frame_after_the_card_fails(self):
        self.ffmpeg("-i", self.dir / "render.mp4", "-loop", "1", "-i", self.dir / "card.png", "-filter_complex",
                    "[1:v]scale=180:320[c];[0:v][c]overlay=enable='between(t,2,2.95)':shortest=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p", self.dir / "gap.mp4")
        self.assertEqual(self.run_tool("--check", self.dir / "gap.mp4", "--card", self.dir / "card.png"), 1)

    def test_the_brand_names_the_card_for_each_shape(self):
        brand = self.dir / "brand.json"
        brand.write_text(json.dumps({"end_card": {"9x16": "card.png", "seconds": 1}}), encoding="utf-8")
        self.assertEqual(self.run_tool(self.dir / "render.mp4", self.dir / "done.mp4", "--brand", brand), 0, self.out)
        self.assertIn("the card from 2.00s", self.out)
        brand.write_text("{}", encoding="utf-8")
        self.assertEqual(self.run_tool(self.dir / "render.mp4", self.dir / "done.mp4", "--brand", brand), 1)
        self.assertIn('"end_card": {"9x16"', self.out)


if __name__ == "__main__":
    unittest.main()
