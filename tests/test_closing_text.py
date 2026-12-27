"""The last frame shows what the piece ends on (tools/closing_text.py)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from media_delivery import ffmpeg, run

import closing_text as ct
from test_leak_check import test_font

ROW = '## The request\n\n| # | words | file | order |\n|---|---|---|---|\n| 1 | "{}" | `a.mp4` | 1 |\n'


class Asked(unittest.TestCase):
    def test_the_words_the_request_ends_on(self):
        for said, ends, texts in (("End on the site name, example.com.", True, ["example.com"]),
                                  ('Close with "Book a table" on black.', True, ["Book a table"]),
                                  ("The last thing they see should be tools.example.org/start.", False, ["tools.example.org/start"]),
                                  ("End on our logo.", True, []), ("I flubbed a line at the end, cut that out.", False, []),
                                  ("Close up on her hands.", False, []), ("Send me final.mp4 on Friday.", False, []),
                                  ('End with me saying "see you".', False, [])):
            self.assertEqual((ends, texts), ct.asked(ROW.format(said)), said)

    def test_the_last_cue_counts_when_it_closes_the_piece(self):
        cue = lambda ident, start, end, title: {"id": ident, "start": start, "end": end, "kind": "title", "content": {"title": title}}
        cues = [cue("C1", 0, 4, "Editing on your phone"), cue("C2", 12, 19.6, "Start today")]
        self.assertEqual([("Start today", "C2")], ct.wanted("", cues, 20))
        self.assertEqual([], ct.wanted("", cues[:1], 20))
        self.assertEqual([("example.com", "the request"), ("Start today", "C2")], ct.wanted(ROW.format("End on example.com."), cues, 20))


class LastFrame(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def film(self, name, alpha):
        """A 3 s portrait film with a site name on it and sound that runs 0.3 s longer than the picture."""
        font = test_font().replace("\\", "/").replace(":", "\\:")
        ffmpeg("-f", "lavfi", "-i", "gradients=s=540x960:r=30:d=3:c0=0x103040:c1=0x502030:speed=0.01", "-f", "lavfi", "-i", "sine=440:d=3.3", "-vf",
               f"drawtext=fontfile='{font}':text='example.com':fontsize=64:fontcolor=white:x=60:y=200:alpha='{alpha}'",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", self.dir / name)
        return self.dir / name

    def test_a_site_name_that_faded_out_before_the_end_fails(self):
        check = lambda video: run("closing_text.py", video, "--text", "example.com", "--json", self.dir / "qa" / "closing.json")
        kept = check(self.film("kept.mp4", "1"))
        self.assertEqual(0, kept.returncode, kept.stdout + kept.stderr)
        self.assertEqual([], json.loads((self.dir / "qa" / "closing.json").read_text(encoding="utf-8"))["faults"])
        for name, alpha in (("gone.mp4", "if(lt(t,2.5),1,0)"), ("fading.mp4", "if(lt(t,2.7),1,0.12)")):
            r = check(self.film(name, alpha))
            self.assertEqual(1, r.returncode, r.stdout + r.stderr)
            self.assertRegex(r.stdout, r'FAULT the last frame of \w+\.mp4 (does not show|shows) "example.com"')


if __name__ == "__main__":
    unittest.main()
