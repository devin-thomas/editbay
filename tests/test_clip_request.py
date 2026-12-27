"""clip_request.py: a generated clip is a request with a paste-ready prompt and a placeholder the cut renders with.

Run from the editbay root: python3 -m unittest tests.test_clip_request -v
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG  # noqa: E402

TOOL = ROOT / "tools/clip_request.py"


class ClipRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.list = self.dir / "assets/video-requests.json"
        self.list.parent.mkdir()
        self.env = {**os.environ, "EDITBAY_CONFIG": str(self.dir / "user.json")}

    def tearDown(self):
        self.tmp.cleanup()

    def tool(self, *args):
        return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=self.env)

    def add(self):
        return self.tool("add", self.list, "--id", "b3", "--beat", "the server wakes, 12.4 s", "--seconds", "1.5",
                         "--shows", "a server rack lighting up", "--prompt", "Slow dolly toward a dark server rack",
                         "--size", "320x180", "--fps", "30")

    def test_generation_is_a_request_unless_the_config_says_api(self):
        self.assertEqual(self.tool("mode", "--project", self.dir).stdout.strip(), "request")
        (self.dir / "user.json").write_text('{"video_generation": "api"}', encoding="utf-8")
        self.assertEqual(self.tool("mode", "--project", self.dir).stdout.strip(), "api")
        (self.dir / "editbay.json").write_text('{"video_generation": "request"}', encoding="utf-8")
        self.assertEqual(self.tool("mode", "--project", self.dir).stdout.strip(), "request")
        (self.dir / "editbay.json").write_text('{"video_generation": "sometimes"}', encoding="utf-8")
        self.assertEqual(self.tool("mode", "--project", self.dir).returncode, 2)

    def test_a_request_yields_a_paste_ready_prompt_and_a_renderable_placeholder(self):
        r = self.add()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        page = self.list.with_suffix(".md").read_text(encoding="utf-8")
        self.assertIn("1.5 seconds, 16:9, 320x180", page)
        self.assertIn("```text\nSlow dolly toward a dark server rack\n```", page)
        r = self.tool("check", self.list)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 still a placeholder", r.stdout)

    def test_a_wrong_length_fails_and_the_delivered_clip_is_conformed_in_place(self):
        self.add()
        clip = self.list.parent / "video-requests/b3.mp4"
        mine = self.dir / "from-creator.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=size=640x480:rate=24:duration=1", "-pix_fmt", "yuv420p", str(mine)], check=True)
        clip.write_bytes(mine.read_bytes())  # planted: a clip of the wrong size and length in the slot
        r = self.tool("check", self.list)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("320,180,45", r.stdout)
        r = self.tool("deliver", self.list, "--id", "b3", mine)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.tool("check", self.list)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(json.loads(self.list.read_text(encoding="utf-8"))["requests"][0]["delivered"])


if __name__ == "__main__":
    unittest.main()
