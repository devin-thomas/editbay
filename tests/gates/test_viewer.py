"""Gates that judge what a viewer sees, from the project a render came out of (tools/verify_report.py)."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_project import WORDS, failing, project, render, start as setUpModule, stop as tearDownModule, verify  # noqa: E402,F401
from media import srt  # noqa: E402

import edit_project  # noqa: E402
import verify_report  # noqa: E402
from test_seams import PAGE, a_font  # noqa: E402

REQUEST = '# EDIT: t\n\n## The request\n\n| # | words | file | order |\n|---|---|---|---|\n| 1 | "End on the site name, example.com." | `renders/review.mp4` | 1 |\n'


def gate(name):
    return next(g for g in verify_report.GATES if g.name == name)


def drawn(enable):
    font = a_font().replace("\\", "/").replace(":", "\\:")
    return (f"drawtext=fontfile='{font}':text='example.com':fontsize=60:fontcolor=white:x=60:y=60:box=1:boxcolor=black:boxborderw=16:enable='{enable}'")


class Closing(unittest.TestCase):
    def test_the_requested_site_name_is_on_the_last_frame(self):
        for name, enable, faults in (("held", "gte(t,3.2)", []), ("left", "between(t,3.2,4.5)", ["closing-text"])):
            root = project(f"closing-{name}")
            (root / "EDIT.md").write_text(REQUEST, encoding="utf-8")
            code, text, report = verify(render(root, drawn(enable)))
            seen = [g for g in failing(report) if g != "request"]   # the brief's other fields are empty here
            self.assertEqual(faults, seen, text)
            self.assertIn("closing-text", [g["gate"] for g in report["gates"]])
            if faults:
                self.assertRegex(text, r'does not show "example\.com"[^\n]*\n\s+next hold that text to the last frame.*beats_check\.py')


class Captions(unittest.TestCase):
    def test_a_subtitle_file_lying_in_the_project_is_nobody_s_captions(self):
        root = project("stray")
        srt(root / "notes.srt", [(0.4, 4.4, "something else entirely")])
        find = lambda: edit_project.Project(video, root=root).captions
        video = render(root)
        self.assertEqual("review.srt", Path(find()).name)
        (root / "captions" / "review.srt").unlink()
        self.assertIsNone(find())
        (root / "deliver").mkdir()
        srt(root / "deliver" / "demo.en.srt", [(0.4, 1.3, "every check runs")])
        self.assertIsNone(find())
        (root / "deliver" / "manifest.json").write_text(json.dumps([{"file": "demo.en.srt"}]), encoding="utf-8")
        self.assertEqual("demo.en.srt", Path(find()).name)
        (root / "hf").mkdir()
        (root / "hf" / "index.html").write_text(PAGE, encoding="utf-8")
        self.assertEqual("words.json", Path(find()).name)   # the captions burned into the picture


class Stills(unittest.TestCase):
    def setUp(self):
        self.root = project(self.id())
        self.hf = self.root / "hf"
        self.hf.mkdir()
        (self.hf / "index.html").write_text(PAGE, encoding="utf-8")

    def run_(self):
        run = SimpleNamespace(hf=str(self.hf), frames={"shots": [{"start": 0.0, "end": 5.0}]})
        return verify_report.Run.stills.func(run)

    def shoot(self, place, when=0):
        folder = self.hf / place
        folder.mkdir(parents=True)
        (folder / "frame-00-at-2.5s.png").write_bytes(b"png")
        os.utime(folder / "frame-00-at-2.5s.png", (os.path.getmtime(self.hf / "index.html") + when,) * 2)
        return str(folder)

    def test_stills_are_found_where_hyperframes_writes_them(self):
        with mock.patch.object(verify_report, "run_tool", side_effect=AssertionError("made stills that were there")):
            for n, place in enumerate(("snapshots", ".hyperframes/artifacts/snapshots/a1", ".hyperframes/artifacts/snapshots/b2"), 1):
                self.assertEqual(self.shoot(place, n), self.run_())

    def test_stills_are_made_when_there_are_none_or_the_page_is_newer(self):
        self.shoot(".hyperframes/artifacts/snapshots/old", -60)
        made = lambda *a: (self.shoot(".hyperframes/artifacts/snapshots/new", 5), (0, "ok"))[1]
        with mock.patch.object(verify_report, "run_tool", side_effect=made) as tool:
            self.assertEqual("new", Path(self.run_()).name)
        self.assertEqual(("hf.py", "snapshot"), tool.call_args[0][:2])

    def test_a_snapshot_that_fails_names_its_command(self):
        with mock.patch.object(verify_report, "run_tool", return_value=(1, "no browser")):
            with self.assertRaisesRegex(RuntimeError, r"uv run \S*hf\.py snapshot .* made no stills: no browser"):
                self.run_()


class Look(unittest.TestCase):
    def test_a_second_file_is_described_beside_its_report_or_in_qa(self):
        root = project("look-again")
        shots = [{"start": 0.0, "end": 1.5}, {"start": 1.5, "end": 5.0}]
        run = lambda digest: SimpleNamespace(digest=digest, frames={"shots": shots}, file=lambda n: str(root / "qa" / "final-2" / n), path=lambda *p: str(root.joinpath(*p)))
        first, second = "a" * 64, "b" * 64
        page = root / "qa" / "LOOK.md"
        page.write_text(f"{first[:12]}\n0:00.00 a desk\n0:01.50 a chart\n\n{second[:12]}\n- 0:00.00 a desk, sharper\n", encoding="utf-8")
        described = lambda digest: verify_report.looked_at(run(digest))
        self.assertEqual(({1, 2}, {1}, set()), (described(first), described(second), described("c" * 64)))
        self.assertEqual(["shot 2, 0:01.50-0:05.00, has no line in LOOK.md for this file"], gate("look").check(run(second)).faults)
        (root / "qa" / "final-2").mkdir()
        (root / "qa" / "final-2" / "LOOK.md").write_text(f"{second[:12]}\n0:00.00-0:01.50 a desk\n0:01.60 a chart\n", encoding="utf-8")
        self.assertEqual({1, 2}, described(second))
        page.write_text(f"{second[:12]}\n0:00.00\n0:01.50 ...\n", encoding="utf-8")   # a time with nothing said about it
        (root / "qa" / "final-2" / "LOOK.md").unlink()
        self.assertEqual(set(), described(second))


class NoFace(unittest.TestCase):
    def run_(self, found_by):
        root = project(f"face-{found_by[:4]}")
        path = root / "faces.json"
        path.write_text(json.dumps({"keep_clear": [0.3, 0.3, 0.7, 0.6], "found_by": found_by}), encoding="utf-8")
        return SimpleNamespace(face_map=str(path), face_source="cut/cut.mp4", video="v.mp4", planned=[], file=str,
                               o=SimpleNamespace(face_mode=None, face_offset=0.0))

    def test_nobody_is_told_to_move_a_card_away_from_a_face_that_is_not_there(self):
        for found_by, mode, says in (("face", "detect", "move the card to a free zone"), ("skin tone", "area", "move the card to a free zone"),
                                     ("centred speaker", "area", "nobody was found in cut.mp4")):
            run, modes = self.run_(found_by), []
            covered = lambda name, *a: (modes.append(a[a.index("--mode") + 1]), (1, "COVERED near 2.00s (diff 40.0)"))[1]
            with mock.patch.object(verify_report, "run_tool", side_effect=covered):
                self.assertTrue(gate("face-clear").check(run).faults)
            self.assertEqual(["diff", mode], modes)
            self.assertIn(says, gate("face-clear").fix(run))
        self.assertNotIn("move the card", gate("face-clear").fix(run))
        self.assertRegex(gate("face-clear").fix(run), r"uv run \S*faces\.py cut/cut\.mp4 --speaker")

    def test_a_face_map_without_an_area_is_made_again(self):
        root = project("face-again")
        old = root / "old.faces.json"
        old.write_text('{"samples": [], "detected_in": "0/4"}', encoding="utf-8")
        (root / "cut").mkdir()
        run = SimpleNamespace(faces=str(old), edl="cut/edl.json", hf="hf", o=SimpleNamespace(source=None), first=lambda *p: "cut/cut.mp4",
                              file=lambda n: str(root / "qa" / n),
                              write=lambda n, d: ((root / "qa" / n).write_text(json.dumps(d), encoding="utf-8"), str(root / "qa" / n))[1])
        made = lambda *a: ((root / "qa" / "faces.json").write_text('{"keep_clear": [0, 0, 1, 1]}', encoding="utf-8"), (0, ""))[1]
        with mock.patch.object(verify_report, "run_tool", side_effect=made):
            self.assertEqual("cut/cut.mp4", json.loads(Path(verify_report.Run.face_map.func(run)).read_text(encoding="utf-8"))["video"])


if __name__ == "__main__":
    unittest.main()
