"""Picture faults between frames (tools/frame_metrics.py): each gate passes the good clip and fails its planted fault."""
import json
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media import FPS, clip, ffmpeg, folder, plan, shot, tool  # noqa: E402

ALL = "blank,cut-frame,spike,stutter,flash,seam,hot-pixels"


def setUpModule():
    global DIR, GOOD
    DIR = folder()
    GOOD = clip(DIR / "good.mp4")


def tearDownModule():
    shutil.rmtree(DIR, ignore_errors=True)


class PictureGates(unittest.TestCase):
    def measure(self, video, *facts):
        """{gate: faults} from one run of every picture gate."""
        out = DIR / "m.json"
        code, text = tool("frame_metrics.py", video, "--gate", ALL, "--json", out, *(["--plan", plan(DIR / "plan.json", *facts)] if facts else []))
        found = {g: f for g, f in json.loads(out.read_text(encoding="utf-8"))["faults"].items() if f}
        self.assertEqual(code, 1 if found else 0, text)
        return found

    def only_fault(self, video, gate, at, *facts):
        """The gate reports the planted fault, at its time, and no other gate reports anything."""
        found = self.measure(video, *facts)
        self.assertEqual([gate], list(found), f"planted: {gate}; reported: {found}")
        for f in found[gate]:
            self.assertAlmostEqual(f["t"], at, delta=0.51 if gate == "blank" else 0.05, msg=f["text"])
        return found[gate][0]["text"]

    def test_the_good_clip_passes_every_gate(self):
        self.assertEqual({}, self.measure(GOOD))

    def test_blank_background_under_moving_grain_fails(self):
        blank = clip(DIR / "blank.mp4", "drawbox=c=0x203040:t=fill:enable='between(t,2,4.5)',noise=alls=14:allf=t")
        code, _ = tool("av_qa.py", blank)
        self.assertEqual(code, 0, "whole-frame freeze and black detection cannot see this fault; the blank gate has to")
        self.only_fault(blank, "blank", 2.0)

    def test_grain_alone_is_not_blank(self):
        self.assertEqual({}, self.measure(clip(DIR / "grain.mp4", "noise=alls=14:allf=t")))

    def test_a_caption_over_an_empty_background_is_still_blank(self):
        caption = clip(DIR / "caption.mp4", "drawbox=c=0x203040:t=fill:enable='between(t,2,4.5)',"
                       "drawbox=x='200+mod(t,1)*60':y=310:w=200:h=20:c=white:t=fill:enable='between(t,2,4.5)'")
        self.assertIn("blank", self.measure(caption))

    def test_a_planned_blank_passes(self):
        blank = clip(DIR / "planned.mp4", "drawbox=c=0x203040:t=fill:enable='between(t,2,4.5)'")
        self.assertEqual({}, self.measure(blank, {"kind": "blank", "from": 2.0, "to": 4.5}))

    def test_ungraded_first_frame_after_a_cut_fails(self):
        raw = clip(DIR / "raw.mp4", "eq=brightness=0.14:saturation=0.4:enable='eq(n,45)'")
        self.only_fault(raw, "cut-frame", 1.5)

    def test_one_white_frame_and_one_small_disc_fail(self):
        self.only_fault(clip(DIR / "white.mp4", "drawbox=c=white:t=fill:enable='eq(n,70)'"), "spike", 70 / FPS)
        self.only_fault(clip(DIR / "disc.mp4", "drawbox=x=300:y=120:w=40:h=40:c=white:t=fill:enable='eq(n,70)'"), "spike", 70 / FPS)

    def test_a_small_thing_that_moves_fast_passes_and_a_disc_beside_it_fails(self):
        # Sharp and 40 px further on every frame, as with a short shutter: at any one place it is on one frame only.
        mover = "drawbox=x='abs(mod(t*1200,1200)-600)':y=60:w=36:h=36:c=white:t=fill"
        self.assertEqual({}, self.measure(clip(DIR / "mover.mp4", mover)))
        self.only_fault(clip(DIR / "both.mp4", f"{mover},drawbox=x=300:y=250:w=40:h=40:c=black:t=fill:enable='eq(n,70)'"), "spike", 70 / FPS)

    def test_a_panel_that_is_blank_for_one_frame_fails(self):
        dark = "eq=brightness=-0.4:contrast=0.5"
        self.assertEqual({}, self.measure(clip(DIR / "dark.mp4", dark, cuts=())))
        blank = clip(DIR / "panel.mp4", f"{dark},drawbox=x=160:y=60:w=400:h=240:c=black:t=fill:enable='eq(n,70)'", cuts=())
        self.only_fault(blank, "spike", 70 / FPS)

    def test_a_planned_flash_passes_and_a_missing_or_late_one_fails(self):
        flash = {"kind": "flash", "at": 70 / FPS, "id": "snare"}
        self.assertEqual({}, self.measure(clip(DIR / "flash.mp4", "drawbox=c=white:t=fill:enable='eq(n,70)'"), flash))
        self.assertIn("not in the file", self.only_fault(GOOD, "flash", 70 / FPS, flash))
        late = clip(DIR / "late.mp4", "drawbox=c=white:t=fill:enable='eq(n,71)'")
        self.assertIn("1 late", self.measure(late, flash)["flash"][0]["text"])

    def test_a_capture_that_holds_each_picture_fails(self):
        # 12 frames a picture at 60 fps is 6 at 30: five pictures a second.
        held = clip(DIR / "held.mp4", f"select='not(mod(n,6))',fps={FPS}", cuts=())
        self.assertIn("pictures a second", self.measure(held)["stutter"][0]["text"])
        self.assertEqual({}, self.measure(held, {"kind": "stepped", "from": 0, "to": 5}))

    def test_half_rate_footage_is_not_a_stutter(self):
        self.assertEqual({}, self.measure(clip(DIR / "half.mp4", f"select='not(mod(n,2))',fps={FPS}")))

    def test_one_repeated_frame_in_a_steady_move_fails(self):
        repeat = clip(DIR / "repeat.mp4", f"select='not(eq(n,70))',fps={FPS}")
        self.only_fault(repeat, "stutter", 70 / FPS)

    def test_a_join_that_skips_a_source_frame_fails(self):
        seam = {"kind": "seamless", "at": 2.0}
        one = clip(DIR / "one.mp4", cuts=())
        self.assertEqual({}, self.measure(one, seam))
        skipped = clip(DIR / "skipped.mp4", f"select='not(between(n,60,62))',setpts=N/{FPS}/TB", cuts=())
        self.only_fault(skipped, "seam", 2.0, seam)

    def test_boiling_hot_pixels_are_counted_and_a_highlight_is_not(self):
        # Forty single pixels at new places on every frame, over a dark shot.
        dots = "geq=lum='if(eq(mod(X*31+Y*57+N*7919,5760),0),235,lum(X,Y))':cb='cb(X,Y)':cr='cr(X,Y)'"
        hot = clip(DIR / "hot.mp4", f"eq=brightness=-0.35:contrast=0.4,{dots}", encode=("-qp", "0", "-preset", "veryfast"), length=2.0, cuts=())
        self.assertIn("lone bright pixels", self.measure(hot)["hot-pixels"][0]["text"])
        lamp = clip(DIR / "lamp.mp4", "eq=brightness=-0.35:contrast=0.4,drawbox=x=300:y=150:w=24:h=24:c=white:t=fill")
        self.assertEqual({}, self.measure(lamp))

    def test_grain_does_not_hide_a_frozen_picture(self):
        ffmpeg("-f", "lavfi", "-i", shot(0).split(",loop=")[0] + ",crop=640:360:100:100", "-frames:v", 1, DIR / "still.png")
        ffmpeg("-loop", 1, "-framerate", FPS, "-i", DIR / "still.png", "-t", 4, "-vf", "noise=alls=12:allf=t,format=yuv420p", "-crf", 16, DIR / "grainy.mp4")
        tool("frame_metrics.py", DIR / "grainy.mp4", "--json", DIR / "g.json")
        self.assertGreater(json.loads((DIR / "g.json").read_text(encoding="utf-8"))["frozen_per_30s"], 25)
        tool("frame_metrics.py", GOOD, "--json", DIR / "g.json")
        self.assertLess(json.loads((DIR / "g.json").read_text(encoding="utf-8"))["frozen_per_30s"], 1)


if __name__ == "__main__":
    unittest.main()
