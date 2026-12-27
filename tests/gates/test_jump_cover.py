"""Jumps of the cut in the final build (tools/jump_cover.py, the "jump-joins" gate)."""
import json
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media import FPS, ffmpeg, folder, tool  # noqa: E402

import edit_project  # noqa: E402
import verify_report  # noqa: E402

BIG = "crop=iw/1.12:ih/1.12,scale=640:360"
LABEL = "drawbox=x=180:y=300:w=280:h=36:c=black:t=fill"


def setUpModule():
    """A cut whose picture jumps at 1 s and at 2 s, and the builds made from it."""
    global DIR, CUT
    DIR = folder()
    (DIR / "cut").mkdir()
    CUT = DIR / "cut" / "cut.mp4"
    still = "testsrc2=s=960x540:r=30:d=0.04,noise=alls=60:all_seed=5,gblur=3,loop=-1:1,setpts=N/30/TB,trim=end_frame=30"
    ffmpeg("-filter_complex", ";".join(f"{still},crop=640:360:{x}:{y},setsar=1[s{k}]" for k, (x, y) in enumerate(((0, 0), (90, 60), (10, 0))))
           + ";[s0][s1][s2]concat=n=3:v=1:a=0,format=yuv420p[v]", "-map", "[v]", "-r", FPS, "-c:v", "libx264", "-crf", "12", CUT)
    jumps = [{"t": 1.0, "frame": 30, "changed": 0.4}, {"t": 2.0, "frame": 60, "changed": 0.4}]
    (DIR / "cut" / "JUMPS.json").write_text(json.dumps({"jumps": jumps, "cues": []}), encoding="utf-8")
    (DIR / "cut" / "cut.render.json").write_text(json.dumps({"out": "cut.mp4", "seconds": 3.0, "joins": [{"t": 1.0}, {"t": 2.0}]}), encoding="utf-8")
    (DIR / "cut" / "edl.json").write_text("{}", encoding="utf-8")


def tearDownModule():
    shutil.rmtree(DIR, ignore_errors=True)


def build(name, graph):
    out = DIR / name
    ffmpeg("-i", CUT, "-filter_complex", graph, "-c:v", "libx264", "-crf", "16", out)
    return out


PUNCH = {"id": "J1", "kind": "punch-in", "at": 1.0, "hold": 1.0, "scale": 1.12, "start": 1.0, "end": 2.0}
bare = lambda: build("bare.mp4", LABEL)
punched = lambda: build("punched.mp4", f"[0]split[a][b];[b]{BIG}[c];[a][c]overlay=enable='between(n,30,59)',{LABEL}")


class JumpCover(unittest.TestCase):
    def check(self, cues, render=None, *args):
        sheet = DIR / "beats.resolved.json"
        sheet.write_text(json.dumps({"fps": FPS, "duration": 3.0, "cues": cues}), encoding="utf-8")
        return tool("jump_cover.py", DIR / "cut", "--beats", sheet, *(["--render", render] if render else []), *args)

    def test_each_uncovered_join_is_named_with_the_cue_to_add(self):
        code, out = self.check([{"id": "C01", "kind": "title", "zone": "top", "start": 0.5, "end": 2.5}], bare())
        self.assertEqual(code, 1)
        self.assertRegex(out, r"FAULT jump-joins +1\.000s join 1 of 2")
        self.assertRegex(out, r"FAULT jump-joins +2\.000s join 2 of 2")
        self.assertIn('"kind": "punch-in", "at": 1.0, "hold": 1.0, "scale": 1.12', out)

    def test_a_punch_in_that_is_drawn_hides_both_of_its_ends(self):
        self.assertEqual(self.check([PUNCH], punched())[0], 0)
        self.assertEqual(self.check([PUNCH])[0], 0)   # the plan alone, before anything is rendered

    def test_a_cue_the_render_does_not_show_fails(self):
        code, out = self.check([PUNCH], bare())
        self.assertEqual(code, 1)
        self.assertIn("J1 is in the beat sheet and not in the render", out)

    def test_a_punch_in_that_runs_over_a_join_does_not_hide_it(self):
        code, out = self.check([dict(PUNCH, start=0.5, end=1.5)])
        self.assertEqual(code, 1)
        self.assertEqual(out.count("FAULT"), 2)

    def test_a_full_picture_over_the_joins_hides_them(self):
        covered = build("covered.mp4", "drawbox=c=blue:t=fill:enable='between(n,20,70)'")
        self.assertEqual(self.check([{"id": "J1", "kind": "cover", "zone": "full", "start": 0.67, "end": 2.37}], covered)[0], 0)
        self.assertEqual(self.check([], covered)[0], 0)   # a scene made by hand has no cue of these kinds

    def test_fix_puts_the_cues_in_the_sheet_and_the_check_passes(self):
        sheet = DIR / "beats.json"
        sheet.write_text(json.dumps({"fps": FPS, "duration": 3.0, "cues": [{"id": "J1", "kind": "title", "at": 0, "hold": 1}]}), encoding="utf-8")
        code, out = self.check([], None, "--fix", sheet)
        self.assertEqual(code, 0, out)
        cues = json.loads(sheet.read_text(encoding="utf-8"))["cues"]
        self.assertEqual([(c["id"], c["kind"], c.get("at"), c.get("hold"), c.get("scale")) for c in cues],
                         [("J1", "title", 0, 1, None), ("J2", "punch-in", 1.0, 1.0, 1.12)])
        tool("jump_cover.py", DIR / "cut", "--beats", sheet, "--fix", sheet)
        self.assertEqual(len(json.loads(sheet.read_text(encoding="utf-8"))["cues"]), 2)

    def test_the_report_fails_a_build_that_jumps(self):
        (DIR / "beats").mkdir(exist_ok=True)
        (DIR / "beats" / "beats.json").write_text(json.dumps({"fps": FPS, "duration": 3.0, "cues": []}), encoding="utf-8")
        gate = next(g for g in verify_report.GATES if g.name == "jump-joins")

        def result(video):
            run = verify_report.Run(str(video), str(DIR / "qa"), None, root=str(DIR))
            self.assertTrue(verify_report.applies(gate, run))
            return verify_report.measure(gate, run), gate.fix(run)
        got, fix = result(bare())
        self.assertEqual(len(got.faults), 2, got)
        self.assertRegex(fix, r"^uv run .*jump_cover\.py .*--fix .*beats\.json && uv run .*beats_check\.py ")
        self.assertEqual(result(punched())[0].faults, [])
        self.assertFalse(verify_report.applies(gate, verify_report.Run(str(CUT), str(DIR / "qa"), None, root=str(DIR))))   # the cut itself


if __name__ == "__main__":
    unittest.main()
