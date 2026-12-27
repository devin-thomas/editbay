"""Gates whose tools live elsewhere in editbay, each on a good input and on its planted fault, run the way the report runs them."""
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media import WORDS, clip, ffmpeg, folder, voice, words_json  # noqa: E402

import verify_report  # noqa: E402
from verify_report import run_tool  # noqa: E402


def setUpModule():
    global DIR, GOOD
    DIR = folder()
    GOOD = clip(DIR / "good.mp4")


def tearDownModule():
    shutil.rmtree(DIR, ignore_errors=True)


def write(name, data):
    (DIR / name).write_text(json.dumps(data), encoding="utf-8")
    return DIR / name


class Neighbours(unittest.TestCase):
    def test_cuts_off_the_beat(self):
        run_tool("frame_metrics.py", GOOD, "--json", DIR / "frames.json")
        align = lambda beats: run_tool("beat_grid.py", "align", "--cuts", DIR / "frames.json", "--beats", write("grid.json", {"beats": beats}),
                                       "--tolerance-ms", 34)[0]
        self.assertEqual(0, align([0, 0.75, 1.5, 2.25, 3.0, 3.75]))
        self.assertEqual(1, align([0, 0.8, 1.6, 2.4, 3.2, 4.0]))

    def test_loudness_against_a_target(self):
        sound = DIR / "loud.wav"
        run_tool("loudness.py", voice(DIR / "raw.wav"), "--normalize", sound, "--target", -14, "--tp", -1.5)
        self.assertEqual(0, run_tool("loudness.py", sound, "--target", -14, "--tp", -1)[0])
        self.assertEqual(1, run_tool("loudness.py", sound, "--target", -18, "--tp", -1)[0])

    def test_a_missing_word(self):
        planned = words_json(DIR / "planned.json")
        self.assertEqual(0, run_tool("transcript_diff.py", planned, words_json(DIR / "same.json"))[0])
        self.assertEqual(1, run_tool("transcript_diff.py", planned, words_json(DIR / "short.json", WORDS[:4] + WORDS[5:]))[0])

    def test_word_times_away_from_the_plan(self):
        planned = words_json(DIR / "planned.json")
        self.assertEqual(0, run_tool("caption_sync.py", words_json(DIR / "heard.json", shift=0.04), planned, "--words")[0])
        self.assertEqual(1, run_tool("caption_sync.py", words_json(DIR / "heard.json", shift=0.5), planned, "--words")[0])
        self.assertEqual(0, run_tool("caption_sync.py", words_json(DIR / "heard.json", shift=0.5), planned, "--words", "--offset", 0.5)[0])

    def test_an_edge_in_the_middle_of_speech(self):
        source = voice(DIR / "talk.wav")
        edl = lambda out: write("edl.json", {"source": "talk.wav", "keep": [{"in": 0.33, "out": out, "label": "one"}, {"in": 1.83, "out": 2.87, "label": "two"}]})
        self.assertEqual(0, run_tool("keep_edges.py", edl(1.37), "--source", source, "--asr", "off")[0])
        self.assertEqual(1, run_tool("keep_edges.py", edl(1.15), "--source", source, "--asr", "off")[0])

    def test_a_card_over_the_face(self):
        faces = write("faces.json", {"keep_clear": [0.4, 0.2, 0.6, 0.6]})
        beside = clip(DIR / "beside.mp4", "drawbox=x=20:y=60:w=180:h=200:c=white:t=fill")
        over = clip(DIR / "over.mp4", "drawbox=x=240:y=60:w=180:h=200:c=white:t=fill")
        check = lambda video, *more: run_tool("face_clear.py", "--source", GOOD, "--render", video, "--faces", faces, "--every", 1.0, *more)[0]
        self.assertEqual(0, check(beside))
        self.assertEqual(1, check(over))
        self.assertEqual(0, check(over, "--skip", "0-5"))

    def gate(self, name, **run):
        """The faults one row of the report finds, through its own command line."""
        row = next(g for g in verify_report.GATES if g.name == name)
        return row.check(SimpleNamespace(**{"file": lambda n: DIR / n, **run})).faults

    def test_an_end_card_that_is_not_the_brand_s(self):
        ffmpeg("-f", "lavfi", "-i", "smptehdbars=s=640x360:d=0.04", "-frames:v", 1, DIR / "card.png")
        ffmpeg("-loop", 1, "-framerate", 30, "-i", DIR / "card.png", "-t", 1, "-pix_fmt", "yuv420p", DIR / "carded.mp4")
        brand = write("brand.json", {"end_card": {"16x9": "card.png"}})
        self.assertEqual([], self.gate("end-card", video=DIR / "carded.mp4", brand=brand))
        self.assertIn("differs from card.png", self.gate("end-card", video=GOOD, brand=brand)[0])

    def test_private_text_on_a_few_frames(self):
        shown = "drawtext=text='{}':fontsize=40:x=60:y=150:fontcolor=white:box=1:boxcolor=black:boxborderw=12:enable='between(n,40,59)'"
        patterns = DIR / "patterns.txt"
        patterns.write_text("secret plan\n", encoding="utf-8")
        video = lambda text: clip(DIR / f"{text.split()[0]}.mp4", "drawbox=c=0x203040:t=fill," + shown.format(text), size="1280x720")
        self.assertEqual([], self.gate("leak", video=video("public notes"), patterns=[str(patterns)]))
        self.assertRegex(self.gate("leak", video=video("secret plan"), patterns=[str(patterns)])[0], r"LEAK 1\.3\d+-2\.0")

    def test_a_sentence_of_the_request_without_a_file(self):
        root = DIR / "brief"
        root.mkdir()
        (root / "request.md").write_text("Make the trailer. Then a vertical cut.", encoding="utf-8")
        run_tool("edit_brief.py", "start", root / "EDIT.md", "--watched-on", "desktop")
        text = (root / "EDIT.md").read_text(encoding="utf-8").replace("1. \n2. \n3. \n", "1. A jump\n2. A number\n3. A question\n")
        for key in ("Goal", "Audience", "Why it matters to them"):
            text = text.replace(f"- {key}:", f"- {key}: something specific", 1)
        first = text.replace(" |  |  |", " | `deliver/a.mp4` | 1 |", 1)
        faults = lambda brief: ((root / "EDIT.md").write_text(brief, encoding="utf-8"),
                                self.gate("request", video=str(root / "renders" / "a.mp4"), path=lambda n: root / n))[1]
        self.assertEqual([], faults(first.replace(" |  |  |", " | `deliver/b.mp4` | 2 |", 1)))
        self.assertIn("row 2", faults(first)[0])

    def test_the_browser_check_counts_only_when_it_finished_clean(self):
        run = SimpleNamespace(hf="hf", write=lambda *a: None)
        for text, clean in (('{"ok": true, "lint": {"ok": true}, "layout": {"ok": true}}', True),
                            ('{"ok": false, "layout": {"ok": false, "findings": ["two lines overlap"]}}', False),
                            ('{"ok": false, "status": "PENDING", "phase": "browser", "detail": "timed out"}', False), ("no output", False)):
            with mock.patch.object(verify_report, "run_tool", return_value=(0 if clean else 1, text)):
                self.assertEqual(clean, not verify_report.check_composition(run).faults, text)


if __name__ == "__main__":
    unittest.main()
