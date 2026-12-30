"""The editbay command, from the creator's words to the delivered file, with the real tools behind it."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from media_delivery import TOOLS

sys.path.insert(0, str(Path(__file__).resolve().parent / "gates"))
from media import clip, ffmpeg  # noqa: E402  panning shots that every picture gate passes

import records  # noqa: E402
from edit_project import Project, sha256  # noqa: E402

FLASH = "drawbox=c=white:t=fill:enable='eq(n,70)'"
FINDINGS = "# Round findings\n\n## Findings\n| id | sev | at | problem | evidence | suggested fix |\n|---|---|---|---|---|---|\n"


class Command(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.job = self.dir / "job"
        self.env = {**os.environ, "EDITBAY_CONFIG": str(self.dir / "none.json"), "EDITBAY_RECORDS": str(self.dir / "records.jsonl")}

    def eb(self, *args, cwd=None, code=None):
        r = subprocess.run([sys.executable, str(TOOLS / "editbay.py"), *map(str, args)], cwd=cwd or self.job, env=self.env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        if code is not None:
            self.assertEqual(code, r.returncode, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def new(self, kind):
        (self.dir / "ask.txt").write_text("Show three charts.\nEnd on the green one.\n", encoding="utf-8")
        text = self.eb("new", self.job, "--request", self.dir / "ask.txt", "--kind", kind, "--title", "Three charts", "--picture", "rendered",
                       cwd=self.dir, code=0)
        self.assertIn("OPEN  brief", text)
        brief = (self.job / "EDIT.md").read_text(encoding="utf-8")
        for n in (1, 2):
            brief = brief.replace('." |  |  |', f'." | deliver/charts.mp4 | {n} |', 1)
        for name in ("Goal", "Audience", "Why it matters to them"):
            brief = brief.replace(f"- {name}:\n", f"- {name}: clear charts\n")
        brief = brief.replace("1. \n2. \n3. \n", "1. a claim\n2. a number\n3. a question\n")
        brief = brief.replace("## Route and machines\n", "## Route and machines\n\nbeat-sheet, motion-build\n")
        (self.job / "EDIT.md").write_text(brief, encoding="utf-8")
        (self.job / "renders").mkdir()
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=5", "-af", "volume=7dB", self.dir / "tone.wav")
        self.assertIn("motion-build", self.eb("next", code=1))   # nothing is rendered: the route is what is next

    def passes(self, video, verdict="PASS"):
        """A check of these bytes on record, held against the project as it is."""
        report = self.job / "qa" / f"seed-{sha256(video)[:8]}" / "report.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps({"sha256": sha256(video), "verdict": verdict, "gates": []}), encoding="utf-8")
        with mock.patch.dict(os.environ, self.env):
            records.add(self.job, "check", sha256=sha256(video), verdict=verdict, gates=9, failed=[], video=str(video), report=str(report),
                        against=Project(str(video), root=str(self.job)).held_against())

    def configured(self, **new):
        path = self.job / "editbay.json"
        path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **new}), encoding="utf-8")

    def looked(self, name):
        video = self.job / "renders" / name
        page = max((self.job / "qa").rglob("LOOK.md"), key=lambda p: sha256(video)[:12] in p.read_text(encoding="utf-8"))
        text = page.read_text(encoding="utf-8")
        for row, words in (("0:00.00-0:01.50", "a chart pans"), ("0:01.50-0:03.00", "the same chart, turned"), ("0:03.00-0:05.00", "a green chart pans")):
            text = text.replace(f"{row}\n", f"{row} {words}\n")
        page.write_text(text, encoding="utf-8")

    @unittest.skipUnless(shutil.which("uv") and shutil.which("npx"), "needs uv and npx")
    def test_from_the_request_to_the_delivered_file(self):
        self.new("explainer")
        flashing = clip(self.job / "renders" / "one.mp4", FLASH, audio=self.dir / "tone.wav")
        text = self.eb("go", code=1)
        self.assertIn("2.333s", text)                  # the planted flash, by its time
        self.assertNotIn("critic ", text.split("OPEN  check")[1].split("## ")[0])
        self.assertIn("spike", self.eb("pass", flashing, code=1))

        clip(self.job / "renders" / "two.mp4", audio=self.dir / "tone.wav")
        self.assertIn("video=renders/two.mp4", self.eb("next", code=1))   # two renders: one is named
        self.eb("set", "video=renders/two.mp4", code=0)
        self.assertIn("never checked", self.eb("next", code=1))
        text = self.eb("go", code=1)                       # looking is the agent's
        self.assertIn("LOOK.md", text)
        self.assertIn("3 of 3 shots are not described", text)
        self.assertIn("OPEN  check", self.eb("next", code=1))
        self.assertNotIn("has changed since", self.eb("next", code=1))   # the lines the check wrote there itself are no news
        self.looked("two.mp4")
        self.eb("go", code=1)
        self.assertIn("the same chart, turned", self.eb("shots", code=0))
        text = self.eb("go", code=1)
        self.assertIn("done  check", text)
        round_1 = self.job / "qa" / "critic" / "round-1"
        self.assertIn(str(round_1.resolve()), text)     # opened, packed, and handed over
        self.assertTrue((round_1 / "brief.md").is_file())
        self.assertFalse((self.job / "deliver").exists())

        (round_1 / "findings.md").write_text(FINDINGS + "| F1 | P0 | 0:02 | the total is wrong | frame 60 | fix it |\n", encoding="utf-8")
        self.assertIn("the total is wrong", self.eb("go", code=1))
        clip(self.job / "renders" / "three.mp4", "hue=h=20", audio=self.dir / "tone.wav")
        self.eb("set", "video=renders/three.mp4", code=0)
        self.eb("go", code=1)
        self.looked("three.mp4")
        text = self.eb("go", code=1)
        self.assertIn("round-2", text, "\n".join(line for line in text.splitlines() if line.startswith(("FAIL", "  ")))[-1500:])
        (self.job / "qa" / "critic" / "round-2" / "findings.md").write_text(FINDINGS, encoding="utf-8")
        self.assertIn("The video is out", self.eb("go", code=0))

        out = self.job / "deliver" / "charts.mp4"
        page = json.loads((self.job / "review" / "review.json").read_text(encoding="utf-8"))
        self.assertFalse([i["title"] for i in page["items"] if i["title"].startswith("Draft")])
        copied = self.dir / "elsewhere.mp4"
        shutil.copy(out, copied)
        self.assertIn("PASS", self.eb("pass", copied, cwd=self.dir, code=0))   # a copy, wherever it lies
        copied.write_bytes(copied.read_bytes() + b"\0")
        self.assertIn("never checked", self.eb("pass", copied, cwd=self.dir, code=1))
        self.assertRegex(self.eb("log", code=0), r"(?s)FAIL one\.mp4.*round 1: ONE MORE PASS.*round 2: SHIP.*deliver")

        (self.job / "review" / "notes.json").write_text(json.dumps([{"id": 1, "round": 1, "target": out.name, "time": 2, "words": "make it blue",
                                                                     "state": "open"}]), encoding="utf-8")
        self.assertIn("make it blue", self.eb("next", code=1))
        clip(self.job / "renders" / "three.mp4", "hue=h=200", audio=self.dir / "tone.wav")   # rendered again under the same name
        self.assertIn("OPEN  check", self.eb("next", code=1))

    def test_records_typed_by_hand_count_for_nothing(self):
        self.new("talk")
        video = clip(self.job / "renders" / "one.mp4")
        entry = {"event": "check", "when": "2026-12-29T05:17:00", "sha256": sha256(video), "verdict": "PASS", "gates": 14, "failed": []}
        path = self.job / ".editbay" / "records.jsonl"
        path.parent.mkdir()
        path.write_text(json.dumps(entry) + "\n" + json.dumps({**entry, "seal": "0" * 24}) + "\n", encoding="utf-8")
        (self.job / "qa").mkdir()
        (self.job / "qa" / "report.json").write_text(json.dumps({"sha256": sha256(video), "verdict": "PASS", "gates": []}), encoding="utf-8")
        text = self.eb("next", code=1)
        self.assertIn("2 lines", text)
        self.assertIn("OPEN  check", text)
        self.eb("pass", video, code=1)
        self.passes(video)
        self.assertIn("done  check", self.eb("next"))

    def test_a_video_nobody_checked_is_a_draft_on_the_page(self):
        self.new("talk")
        out = self.job / "deliver"
        out.mkdir()
        clip(out / "by-hand.mp4", audio=self.dir / "tone.wav")
        (out / "manifest.json").write_text(json.dumps([{"variant": "master", "file": "by-hand.mp4"}]), encoding="utf-8")
        self.eb("tool", "review_page", "build", out, code=0)
        item = json.loads((self.job / "review" / "review.json").read_text(encoding="utf-8"))["items"][0]
        self.assertTrue(item["title"].startswith("Draft"), item)
        self.assertIn("haven't run", item["status"])

    def test_a_check_stands_while_what_it_was_held_against_does(self):
        self.new("talk")
        video = clip(self.job / "renders" / "one.mp4", audio=self.dir / "tone.wav")
        loose = self.dir / "loose"
        loose.mkdir()
        shutil.copy(video, loose / "copy.mp4")
        with mock.patch.dict(os.environ, self.env):   # a copy checked in a bare folder, with nothing to be held against
            records.add(loose, "check", sha256=sha256(video), verdict="PASS", gates=5, failed=[], video="copy.mp4", report="", against="x")
        self.assertIn("OPEN  check", self.eb("next"))
        self.passes(video)
        self.assertIn("done  check", self.eb("next"))
        (self.job / "privacy.txt").write_text("harbor house\n", encoding="utf-8")
        self.assertIn("OPEN  check", self.eb("next"))

    def test_a_video_leaves_in_the_profile_it_was_checked_with(self):
        self.new("talk")
        self.configured(delivery_profiles={"youtube": {"width": 1920, "height": 1080, "fps": 60, "target_lufs": -14},
                                           "small": {"width": 640, "height": 360, "fps": 30, "target_lufs": -14}})
        video = clip(self.job / "renders" / "one.mp4", audio=self.dir / "tone.wav")
        self.passes(video)
        self.assertIn("master=small", self.eb("next"))
        square = clip(self.job / "renders" / "square.mp4", size="360x360", audio=self.dir / "tone.wav")
        self.eb("set", "video=renders/square.mp4", code=0)
        self.passes(square)
        self.assertIn("master=as-rendered", self.eb("next"))

    @unittest.skipUnless(shutil.which("uv") and shutil.which("npx"), "needs uv and npx")
    def test_every_file_goes_out_under_the_briefs_name_and_again_when_it_changes(self):
        self.new("talk")
        brief = (self.job / "EDIT.md").read_text(encoding="utf-8")
        (self.job / "EDIT.md").write_text(brief.replace("deliver/charts.mp4 | 2", "deliver/charts-vertical.mp4 | 2"), encoding="utf-8")
        wide = clip(self.job / "renders" / "one.mp4", audio=self.dir / "tone.wav")
        tall = clip(self.job / "tall.mp4", size="360x640", audio=self.dir / "tone.wav")
        self.eb("set", "video=renders/one.mp4", "file.vertical=tall.mp4", code=0)
        self.passes(wide)
        self.passes(tall)
        self.assertIn("The video is out", self.eb("go", code=0))
        out = self.job / "deliver"
        self.assertEqual([sha256(wide), sha256(tall)], [sha256(out / "charts.mp4"), sha256(out / "charts-vertical.mp4")])
        clip(self.job / "tall.mp4", "hue=h=40", size="360x640", audio=self.dir / "tone.wav")
        self.assertIn("OPEN  deliver", self.eb("next", code=1))
        self.passes(tall)
        self.eb("go", code=0)
        self.assertEqual(sha256(tall), sha256(out / "charts-vertical.mp4"))
        self.eb("set", "summary=Three charts.", code=0)
        self.assertIn("OPEN  deliver", self.eb("next", code=1))

    def test_time_that_is_up_ends_the_critic(self):
        self.new("music")
        self.passes(clip(self.job / "renders" / "one.mp4", audio=self.dir / "tone.wav"))
        self.assertIn("OPEN  critic", self.eb("next"))
        self.eb("tool", "critic_gate", "qa/critic", "--stop-at", "2020-01-01T00:00", "--status", code=0)
        text = self.eb("next")
        self.assertIn("has passed", text)
        self.assertIn("OPEN  deliver", text)

    def test_a_broken_config_is_left_as_it_is(self):
        self.new("talk")
        broken = '{"delivery_profiles": {"small": {}},}'
        (self.job / "editbay.json").write_text(broken, encoding="utf-8")
        self.assertIn("not valid JSON", self.eb("set", "title=x", self.job, cwd=self.dir, code=1))
        self.assertEqual(broken, (self.job / "editbay.json").read_text(encoding="utf-8"))

    def test_what_is_named_once_is_kept_as_the_projects_own_path(self):
        self.new("talk")
        (self.job / "sound").mkdir()
        (self.job / "sound" / "bed.wav").write_bytes(b"x")
        self.eb("set", "mix=bed.wav", "summary=Three charts, checked", cwd=self.job / "sound", code=0)
        config = json.loads((self.job / "editbay.json").read_text(encoding="utf-8"))
        self.assertEqual({"mix": "sound/bed.wav"}, config["check"])
        self.assertEqual(("talk", "Three charts, checked"), (config["job"]["kind"], config["job"]["summary"]))
        self.eb("set", "mix=", code=0)
        self.assertEqual({}, json.loads((self.job / "editbay.json").read_text(encoding="utf-8"))["check"])
        self.assertIn("no key 'colour'", self.eb("set", "colour=red", code=1))
        self.assertIn("there is no gone.wav", self.eb("set", "mix=gone.wav", code=1))

    def test_a_folder_that_holds_the_request_becomes_a_project_as_it_is(self):
        self.job.mkdir()
        (self.job / "request.md").write_text("Show three charts.\n", encoding="utf-8")
        self.assertIn("editbay new . --kind", self.eb("next", code=1))
        self.eb("new", ".", "--kind", "talk", code=0)
        self.assertEqual("Show three charts.\n", (self.job / "request.md").read_text(encoding="utf-8"))

    def test_the_preflight_of_an_unchecked_project_file_points_at_the_checks(self):
        self.new("talk")
        video = clip(self.job / "renders" / "one.mp4", audio=self.dir / "tone.wav")
        self.assertIn("editbay.py go", self.eb("tool", "deliver", "--preflight", video, code=1).replace('"', "").replace("'", ""))
        self.passes(video)
        self.eb("tool", "deliver", "--preflight", video, code=0)
        loose = clip(self.dir / "loose.mp4", "hue=h=90", audio=self.dir / "tone.wav")
        self.eb("tool", "deliver", "--preflight", loose, code=0)   # somebody's file, from anywhere

    def test_a_new_sentence_from_the_creator_opens_the_brief_again(self):
        self.new("talk")
        with open(self.job / "request.md", "a", encoding="utf-8") as f:
            f.write("Put the date in the corner.\n")
        self.assertIn("OPEN  brief", self.eb("next", code=1))
        self.assertIn('row 3 ("Put the date in the corner.")', self.eb("go", code=1))

    def test_every_tool_runs_by_name(self):
        self.job.mkdir()
        self.assertIn("loudness", self.eb("tools", "loudness", code=0))
        self.assertIn("--target", self.eb("tool", "loudness", "--help", code=0))
        self.assertIn("editbay tools", self.eb("tool", "loudnes", code=1))


if __name__ == "__main__":
    unittest.main()
