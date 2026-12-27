"""cut_review's page data and media, and contact_sheet's joined view of picture, level and words."""
import json
from pathlib import Path
import re
import tempfile
import unittest

import numpy as np
from PIL import Image

from cut_media import SR, ffmpeg, run, streams, transcript, video, voice, wav


class Review(unittest.TestCase):
    WORDS = [(0.3, 0.5, "the"), (0.55, 0.9, "app"), (0.95, 1.4, "saves"), (1.45, 1.8, "tim-"),
             (3.0, 3.2, "the"), (3.25, 3.6, "app"), (3.65, 4.1, "saves"), (4.15, 4.6, "time."), (6.5, 7.1, "Enjoy")]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        src = video(self.dir / "take.mov", wav(self.dir / "a.wav", voice([(a, b) for a, b, _ in self.WORDS], 7.6)), 7.6, 10)
        words = transcript(self.dir / "final.json", self.WORDS)
        r = run("cut_plan.py", words, "--media", src, "--out", self.dir / "cut", "--picture", "off", "--asr", "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.edl = self.dir / "cut/edl.json"

    def page(self):
        r = run("cut_review.py", self.edl)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = (self.dir / "cut/review/index.html").read_text(encoding="utf-8")
        return r.stdout, text, json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', text, re.S).group(1))

    def test_the_page_holds_every_removal_with_its_words_its_join_and_its_takes(self):
        out, text, data = self.page()
        edl = json.loads(self.edl.read_text(encoding="utf-8"))
        self.assertEqual([x["id"] for x in data["removed"]], [x["id"] for x in edl["remove"]])
        pause = next(x for x in data["removed"] if x["in"] > 4 and x["out"] < 7)
        self.assertEqual((pause["before"][-5:], pause["after"]), ("time.", "Enjoy"))
        length = float(streams(self.dir / "cut/review/cut.m4a")["format"]["duration"])
        self.assertAlmostEqual(length, edl["stats"]["cut_s"], delta=0.1)
        self.assertTrue(0 < pause["join"] < length)
        self.assertEqual([t["words"] for t in data["takes"][0]["takes"]], ["the app saves tim-", "the app saves time."])
        for name in ("source0.m4a", "t1-1.jpg", "t1-2.jpg", data["decide"][0]["strip"]):
            self.assertGreater((self.dir / "cut/review" / name).stat().st_size, 0, name)
        self.assertNotRegex(text, r"https?://")  # nothing is fetched from anywhere
        self.assertIn("--decisions", out)

    def test_saved_answers_change_only_what_they_name(self):
        _, _, data = self.page()
        before = json.loads(self.edl.read_text(encoding="utf-8"))
        x = next(x for x in data["removed"] if x["in"] > 4 and x["out"] < 7)
        saved = self.dir / "cut/review/decisions.json"
        saved.write_text(json.dumps({"restore": [x["id"]], "cut": [], "takes": {"t1": 1}, "places": {x["id"]: {k: x[k] for k in ("src", "in", "out")}}}),
                         encoding="utf-8")
        r = run("cut_plan.py", "--replan", self.edl, "--decisions", saved)
        self.assertEqual(r.returncode, 0, r.stderr)
        after = json.loads(self.edl.read_text(encoding="utf-8"))
        self.assertNotIn(x["id"], [y["id"] for y in after["remove"]])
        self.assertEqual([t["used"] for t in after["takes"][0]["takes"]], [True, False])
        self.assertLessEqual({y["id"] for y in before["remove"]} - {x["id"]}, {y["id"] for y in after["remove"]})
        _, _, again = self.page()
        self.assertEqual([y["id"] for y in again["restored"]], [x["id"]])
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["restore"], [x["id"]])  # a new page keeps saved answers


class Sheets(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_a_join_shows_the_picture_change_the_click_and_the_word_at_the_cut(self):
        x = voice([(0.3, 1.2), (1.5, 1.98), (2.0, 2.9), (3.4, 4.3)], 5)
        x[int(3.1 * SR):int(3.12 * SR)] = 0.8  # a 20 ms click with no voice in it
        cut = video(self.dir / "cut.mp4", None, 5, 30, picture="color=c=red:s=320x180:r=30:d=2[a];color=c=blue:s=320x180:r=30:d=3[b];[a][b]concat=n=2")
        ffmpeg("-i", cut, "-i", wav(self.dir / "a.wav", x), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", self.dir / "c.mp4")
        (self.dir / "c.render.json").write_text(json.dumps({"joins": [{"t": 2.0}]}), encoding="utf-8")
        (self.dir / "words.cut.json").write_text(json.dumps([{"text": "imagin", "start": 1.5, "end": 1.98}]), encoding="utf-8")
        r = run("contact_sheet.py", self.dir / "c.mp4", "--joins")
        self.assertEqual(r.returncode, 0, r.stderr)
        im = np.asarray(Image.open(r.stdout.strip()).convert("RGB")).astype(int)
        at = lambda t: int((t - 2.0 + 1.5) / 3 * 1920)
        self.assertGreater(im[60, 5 * 192 - 20, 0], 150)      # last frame before the cut is red
        self.assertGreater(im[60, 5 * 192 + 20, 2], 150)      # first frame after it is blue
        top = 26 + round(190 * 180 / 320)
        level = lambda t: im[top + 10:top + 158, at(t)]
        green = lambda c: (c[:, 1] > c[:, 0] + 60).sum()
        self.assertGreater(green(level(2.4)), 60)             # voice after the cut
        gray = level(3.11)
        self.assertGreater(((abs(gray[:, 0] - gray[:, 1]) < 25) & (gray[:, 0] > 90)).sum(), 90)  # the click, taller, not a voice
        self.assertLess(level(3.2).max(axis=1)[:100].max(), 110)                                  # silence beside it
        words = im[top + 160:top + 210, at(1.5):at(1.7)]
        self.assertGreater((words.min(axis=2) > 200).sum(), 20)                                   # its word is written there

    def test_a_folder_of_snapshots_becomes_one_sheet_in_time_order(self):
        folder = self.dir / "snaps"
        folder.mkdir()
        for t, c in ((10.5, (0, 0, 255)), (2.0, (255, 0, 0)), (0.5, (0, 255, 0))):
            Image.new("RGB", (90, 160), c).save(folder / f"frame-1-at-{t}s.png")
        r = run("contact_sheet.py", folder, "--cols", 3, "--width", 90)
        self.assertEqual(r.returncode, 0, r.stderr)
        im = np.asarray(Image.open(r.stdout.strip()).convert("RGB"))
        self.assertEqual([int(im[100, 40 + 94 * i].argmax()) for i in range(3)], [1, 0, 2])

    def test_a_strip_has_the_last_frame_before_the_cut_and_the_first_after(self):
        cut = video(self.dir / "v.mp4", None, 2, 30, picture="color=c=red:s=320x180:r=30:d=1[a];color=c=blue:s=320x180:r=30:d=1[b];[a][b]concat=n=2")
        r = run("contact_sheet.py", cut, "--around", "1.0", "--width", 100)
        im = np.asarray(Image.open(r.stdout.strip()).convert("RGB"))
        row = im[im.shape[0] // 2 - 20]
        self.assertEqual([int(row[4 + 104 * i + 50].argmax()) for i in range(5)], [0, 0, 2, 2, 2])

    def test_a_moment_takes_one_short_command(self):
        cut = video(self.dir / "v.mp4", None, 1, 30)
        r = run("contact_sheet.py", cut, "--at", "0.2,0.6")
        self.assertEqual(r.stdout.strip(), str(self.dir / "v.sheet_01.jpg"))


if __name__ == "__main__":
    unittest.main()
