"""Every-other-frame jitter (tools/jitter.py): caught on a still and on a moving camera, silent on honest movement."""
import json
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media import FPS, clip, folder, tool  # noqa: E402

SHAKE = "pad=644:360:2:0,crop=640:360:'2+mod(n,2)':0"     # one pixel sideways on every other frame


def setUpModule():
    global DIR, GOOD
    DIR = folder()
    GOOD = clip(DIR / "good.mp4")


def tearDownModule():
    shutil.rmtree(DIR, ignore_errors=True)


class JitterGate(unittest.TestCase):
    def check(self, video, *args):
        code, text = tool("jitter.py", video, *args)
        self.assertEqual(code, int("FAULT" in text), text)
        return code, text

    def test_steady_shots_pass(self):
        self.assertEqual(self.check(GOOD)[0], 0)

    def test_a_shaking_pan_fails(self):
        code, text = self.check(clip(DIR / "shake.mp4", SHAKE, cuts=()))
        self.assertEqual(code, 1, text)

    def test_only_the_shaking_shot_is_named(self):
        cuts = DIR / "cuts.json"
        cuts.write_text(json.dumps({"cuts": [1.5, 3.0]}), encoding="utf-8")
        one = clip(DIR / "one.mp4", "pad=644:360:2:0,crop=640:360:'2+between(n,45,89)*mod(n,2)':0")
        _, text = self.check(one, "--cuts", cuts)
        faults = [line for line in text.splitlines() if line.startswith("FAULT")]
        self.assertEqual(len(faults), 1, text)
        self.assertRegex(faults[0], r"(1\.[5-9]|2\.\d)\ds")

    def test_half_rate_footage_and_a_handheld_sway_pass(self):
        self.assertEqual(self.check(clip(DIR / "half.mp4", f"select='not(mod(n,2))',fps={FPS}"))[0], 0)
        sway = "scale=700:394,crop=640:360:'30+12*sin(n/5)+3*sin(n/2.1)':'17+6*cos(n/4)'"
        self.assertEqual(self.check(clip(DIR / "sway.mp4", sway))[0], 0)

    def test_a_part_that_alternates_passes_and_the_whole_picture_fails(self):
        # The most detailed thing in the shot goes back and forth on its own, as a dancer or a cape does.
        part = "split[a][b];[b]crop=200:200:200:80,noise=alls=60:all_seed=3[c];[a][c]overlay=x='200+4*mod(n,2)':y=80"
        self.assertEqual(self.check(clip(DIR / "part.mp4", part, cuts=()))[0], 0)
        self.assertEqual(self.check(clip(DIR / "all.mp4", f"{part},format=yuv444p,{SHAKE}", cuts=()))[0], 1)

    def test_one_stretch_pair_by_pair(self):
        still = "loop=loop=60:size=1:start=10,trim=end_frame=60"
        self.assertEqual(self.check(clip(DIR / "still.mp4", still, cuts=()), 0.5, 1.5)[0], 0)
        self.assertEqual(self.check(clip(DIR / "stillshake.mp4", f"{still},{SHAKE}", cuts=()), 0.5, 1.5)[0], 1)
        self.assertEqual(self.check(GOOD, 0.2, 1.2, "--moving")[0], 0)


if __name__ == "__main__":
    unittest.main()
