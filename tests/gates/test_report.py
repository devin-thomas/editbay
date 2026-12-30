"""The one command (tools/verify_report.py): it finds the project, runs every gate the video has, and only then says PASS."""
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report_project  # noqa: E402
from report_project import LINES, PROFILE, failing, project, render, say, start as setUpModule, stop as tearDownModule, verify  # noqa: E402,F401
from media import WORDS, clip, srt  # noqa: E402

import edit_project  # noqa: E402
import records  # noqa: E402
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
            self.assertIn("words", measured)   # the project changed, so what reads it is measured
            self.assertFalse({"spike", "jitter", "leak", "loudness"} & set(measured))   # these rest on the file alone
            measured.clear()
            (root / "qa" / "report.json").unlink()   # what a run that was stopped near its end leaves
            verify(video)
            self.assertFalse({"spike", "words"} & set(measured))
            measured.clear()
            render(root, "drawbox=c=white:t=fill:enable='eq(n,70)'")   # other bytes under the same name
            self.assertEqual(1, verify(video)[0])
            self.assertLessEqual({"spike", "jitter", "words"}, set(measured))

    def test_the_verdict_is_on_record_for_these_bytes(self):
        root = project("record")
        video = render(root)
        verify(video)
        self.assertEqual([(edit_project.sha256(video), "PASS")], [(e["sha256"], e["verdict"]) for e in records.read(root, "check")])
        render(root, "drawbox=c=white:t=fill:enable='eq(n,70)'")
        self.assertNotIn(edit_project.sha256(video), [e["sha256"] for e in records.read(root, "check")])
        verify(video)
        self.assertIn("spike", records.last_check(edit_project.sha256(video), root)["failed"])

    def test_text_is_read_off_the_frames_unless_a_renderer_drew_them(self):
        root = project("drawn")
        video = render(root)
        ran = lambda: {g["gate"] for g in verify(video)[2]["gates"]}
        self.assertIn("leak", ran())
        with open(root / "EDIT.md", "a", encoding="utf-8") as f:
            f.write("- Picture: rendered\n")
        self.assertNotIn("leak", ran())
        (root / "privacy.txt").write_text("harbor house\n", encoding="utf-8")   # private words are named, so they are looked for
        self.assertIn("leak", ran())

    def test_captions_made_from_an_earlier_cut_are_not_this_cuts(self):
        root = project("recut")
        (root / "deliver").mkdir()
        shutil.move(root / "captions" / "review.srt", root / "deliver" / "old.en.srt")
        video = render(root)
        for listed, checked in (({"file": "old.en.srt"}, True), ({"file": "old.en.srt", "captions_from": "words.json"}, False)):
            (root / "deliver" / "manifest.json").write_text(json.dumps([listed]), encoding="utf-8")
            self.assertEqual(checked, "captions" in {g["gate"] for g in verify(video)[2]["gates"]})

    def test_an_input_named_once_is_used_by_every_run(self):
        root = project("named")
        (root / "sound" / "mix.wav").rename(root / "bed.wav")
        video = render(root)
        self.assertNotIn("mix-offset", {g["gate"] for g in verify(video)[2]["gates"]})
        config = json.loads((root / "editbay.json").read_text(encoding="utf-8"))
        (root / "editbay.json").write_text(json.dumps({**config, "check": {"mix": "bed.wav"}}), encoding="utf-8")
        self.assertIn("mix-offset", {g["gate"] for g in verify(video)[2]["gates"]})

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
        config = json.loads((root / "editbay.json").read_text(encoding="utf-8"))
        (root / "editbay.json").write_text(json.dumps({**config, "job": {"kind": "music"}}), encoding="utf-8")
        self.assertNotIn("words", {g["gate"] for g in verify(root / "renders" / "review.mp4")[2]["gates"]})   # sung, so nobody's script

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
        self.assertIn("shot 3, 0:03.00-0:05.00, has no words in LOOK.md", text)
        page = (root / "qa" / "LOOK.md").read_text(encoding="utf-8")
        self.assertEqual(f"{digest[:12]}\n0:00.50 a chart pans left\n0:02.00 the second chart\n0:03.00-0:05.00\n", page)   # the line to fill in
        (root / "qa" / "LOOK.md").write_text(page.replace("0:05.00", "0:05.00 the green chart"), encoding="utf-8")
        code, text, report = verify(video)
        self.assertEqual((0, ["a chart pans left", "the second chart", "the green chart"]), (code, [s["shows"] for s in report["shot_table"]]), text)

    def test_only_the_shots_a_new_render_changed_are_looked_at_again(self):
        root = project("rerender")
        self.assertEqual(0, verify(render(root))[0])

        def version(name, *args, **options):
            video = clip(root / "renders" / f"{name}.mp4", *args, audio=report_project.SOUND, **options)
            say(root, video, WORDS, f"qa/{name}")
            (root / "qa" / name / "LOOK.md").unlink()   # nobody has looked at this one
            return video
        again = version("review-2", encode=("-crf", "26", "-preset", "veryfast"))   # the same picture, encoded again
        code, text, report = verify(again)
        self.assertEqual((0, 3, 3), (code, report["shots_described"], report["shots_carried"]), text)
        graded = version("review-3", "hue=h=70:enable='between(t,1.5,2.99)'")
        code, text, report = verify(graded)
        self.assertEqual((1, ["look"], 2), (code, failing(report), report["shots_carried"]), text)
        self.assertIn("shot 2, 0:01.50-0:03.00, has no words", text)
        nudged = version("review-4", "eq=brightness=0.04:enable='between(t,1.5,2.99)'")   # rendered again, and nearly the same
        code, text, report = verify(nudged)
        self.assertEqual((1, ["look"], 2), (code, failing(report), report["shots_described"]), text)
        page = root / "qa" / "review-4" / "LOOK.md"
        self.assertIn("0:01.50-0:03.00 was: the second chart pans left; the wide chart pans left\n", page.read_text(encoding="utf-8"))
        page.write_text(page.read_text(encoding="utf-8").replace("was: the second", "the second, brighter,"), encoding="utf-8")
        self.assertEqual(0, verify(nudged)[0])

    def test_one_line_for_every_shot_describes_none(self):
        root = project("pasted")
        video = render(root)
        (root / "qa" / "LOOK.md").write_text(f"{edit_project.sha256(video)[:12]}\n0:00.00 chart 1\n0:01.50 chart 2\n0:03.00 chart 3\n", encoding="utf-8")
        code, text, report = verify(video)
        self.assertEqual((1, ["look"]), (code, failing(report)))
        self.assertRegex(text, r"shots 1, [23, ]+ have the same line and different pictures")


if __name__ == "__main__":
    unittest.main()
