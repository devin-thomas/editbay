"""The one command (tools/verify_report.py): it finds the project, runs every gate the video has, and only then says PASS."""
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_project import LINES, PROFILE, failing, project, render, start as setUpModule, stop as tearDownModule, verify  # noqa: E402,F401
from media import WORDS, srt  # noqa: E402

import edit_project  # noqa: E402
import verify_report  # noqa: E402


class OneCommand(unittest.TestCase):
    def test_a_good_render_passes_with_no_other_argument(self):
        root = project("good")
        video = render(root)
        code, text, report = verify(video)
        self.assertEqual((code, report["verdict"]), (0, "PASS"), text)
        ran = {g["gate"] for g in report["gates"]}
        self.assertLessEqual({"av-qa", "loudness", "blank", "cut-frame", "spike", "stutter", "jitter", "voice", "mix-offset", "words",
                              "word-times", "captions"}, ran)
        self.assertEqual(report["sha256"], edit_project.sha256(video))
        self.assertRegex(report["editbay"]["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(report["shots"], 3)
        self.assertTrue(report["sheets"] and all(os.path.isfile(p) for p in report["sheets"]))
        page = (root / "qa" / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("**PASS**", page)
        self.assertEqual({g["status"] for g in report["gates"]}, {"PASS"})   # every gate ran, and says so
        measured = []
        real = verify_report.measure
        with mock.patch.object(verify_report, "measure", side_effect=lambda g, r: (measured.append(g.name), real(g, r))[1]):
            self.assertEqual(0, verify(video)[0])
            self.assertEqual({"look"}, set(measured) - {"editbay-version"})   # the same bytes, project and tools
            measured.clear()
            srt(root / "captions" / "review.srt", [(a - 0.3, b, t) for a, b, t in LINES])
            self.assertEqual(["captions"], failing(verify(video)[2]))
            self.assertIn("spike", measured)   # the project changed: everything is measured

    def test_every_fault_is_named_with_its_time_and_the_next_command(self):
        root = project("bad")
        video = render(root, "drawbox=c=white:t=fill:enable='eq(n,70)',eq=brightness=0.14:saturation=0.4:enable='eq(n,45)'",
                       heard=[w for w in WORDS if w[2] != "fault"])
        srt(root / "captions" / "review.srt", [(a - 0.3, b, t) for a, b, t in LINES])
        code, text, report = verify(video)
        self.assertEqual((code, report["verdict"]), (1, "FAIL"))
        self.assertEqual({"spike", "cut-frame", "words", "captions"}, set(failing(report)), text)
        gates = {g["gate"]: g for g in report["gates"]}
        self.assertIn("2.333s", gates["spike"]["faults"][0])
        self.assertIn("fault", gates["words"]["faults"][0])
        self.assertRegex(gates["captions"]["next"], r"^uv run .*caption_sync\.py .*--fix ")
        self.assertTrue(all(g["next"] for g in report["gates"] if g["status"] == "FAIL"))
        self.assertIn(gates["captions"]["next"], text)

    def test_planned_facts_in_the_beat_sheet_count(self):
        hold = "loop=loop=75:size=1:start=50,trim=end_frame=150"
        self.assertIn("av-qa", failing(verify(render(project("still"), hold))[2]))
        root = project("held", planned=[{"kind": "hold", "from": 1.6, "to": 4.3}, {"kind": "flash", "at": 0.7, "id": "snare"}])
        report = verify(render(root, hold))[2]
        self.assertEqual(["planned-flashes"], failing(report))     # the hold is planned; the planned flash is not in the file

    def test_a_voice_without_any_script_asks_for_one(self):
        root = project("unscripted")
        shutil.rmtree(root / "narration")
        shutil.rmtree(root / "captions")
        _, text, report = verify(render(root))
        self.assertEqual(["words"], failing(report), text)
        self.assertIn("script.md", {g["gate"]: g for g in report["gates"]}["words"]["next"])

    def test_the_wrong_loudness_uses_the_profile_and_prints_the_fix(self):
        root = project("quiet")
        (root / "editbay.json").write_text(json.dumps({"delivery_profiles": {"test": {**PROFILE, "target_lufs": -20}}}), encoding="utf-8")
        report = verify(render(root))[2]
        self.assertEqual(["loudness"], failing(report))
        self.assertIn("--target -20", {g["gate"]: g for g in report["gates"]}["loudness"]["next"])

    def test_shots_described_are_counted_for_this_file_only(self):
        root = project("look")
        video = render(root)
        digest = edit_project.sha256(video)
        (root / "qa" / "LOOK.md").write_text(f"{digest[:12]}\n0:00.50 a chart pans left\n0:02.00 the second chart\n", encoding="utf-8")
        code, text, report = verify(video)
        self.assertEqual((1, 2, ["look"]), (code, report["shots_described"], failing(report)))
        self.assertIn("shot 3, 0:03.00-0:05.00, has no line in LOOK.md", text)
        self.assertRegex(text, rf"write \S*LOOK\.md: first line {digest[:12]}")
        (root / "qa" / "LOOK.md").write_text("another file\n0:00.50 a chart\n", encoding="utf-8")
        self.assertEqual(0, verify(video)[2]["shots_described"])


if __name__ == "__main__":
    unittest.main()
