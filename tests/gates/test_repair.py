"""A repair on a reviewed video (tools/verify_report.py): the notes are closed, and nothing else changed."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report_project as rp  # noqa: E402
from report_project import failing, project, render, say, start as setUpModule, stop as tearDownModule, verify  # noqa: E402,F401
from media import WORDS, clip  # noqa: E402


class Repair(unittest.TestCase):
    def test_another_render_keeps_its_own_report_and_a_repair_is_held_against_the_last_pass(self):
        root = project("repair")
        first = render(root)
        self.assertEqual(0, verify(first)[0])
        (root / "review").mkdir()
        note = {"id": "n1", "round": 1, "target": "16:9", "time": 2.0, "words": "add the card", "state": "open", "evidence": ""}
        (root / "review" / "notes.json").write_text(json.dumps([note]), encoding="utf-8")
        card = "drawbox=x=200:y=120:w=200:h=80:c=orange:t=fill:enable='between(n,50,80)'"
        second = clip(root / "renders" / "review-2.mp4", card, audio=rp.SOUND)
        say(root, second, WORDS, "qa/review-2")
        code, text, report = verify(second, "--against", first)
        self.assertEqual(["review-notes"], failing(report), text)
        (root / "review" / "notes.json").write_text(json.dumps([{**note, "state": "done", "evidence": "renders/review-2.mp4 at 0:02"}]), encoding="utf-8")
        code, text, report = verify(second, "--against", first)
        self.assertEqual(0, code, text)
        self.assertIn("1.5:3", {g["gate"]: g for g in report["gates"]}["unchanged"]["measured"])
        self.assertTrue((root / "qa" / "review-2" / "REPORT.md").exists())
        dark = clip(root / "renders" / "review-3.mp4", f"{card},lutyuv=y=val*0.6:enable='gte(n,90)'", audio=rp.SOUND)
        say(root, dark, WORDS, "qa/review-3")
        report = verify(dark, "--against", first)[2]
        self.assertEqual(["unchanged"], failing(report))
        self.assertIn("--restore", {g["gate"]: g for g in report["gates"]}["unchanged"]["next"])


if __name__ == "__main__":
    unittest.main()
