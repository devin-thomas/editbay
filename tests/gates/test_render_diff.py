"""A repair changes only what it names (tools/render_diff.py)."""
import json
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media import FPS, clip, ffmpeg, folder, tool, voice  # noqa: E402

CARD = "drawbox=x=200:y=120:w=200:h=80:c=orange:t=fill:enable='between(n,50,69)'"     # frames 50-69: 1.667-2.333 s
SPAN = f"{50 / FPS:.4f}:{70 / FPS:.4f}"


def setUpModule():
    global DIR, OLD, SOUND
    DIR = folder()
    SOUND = voice(DIR / "voice.wav")
    OLD = clip(DIR / "old.mp4", audio=SOUND)


def tearDownModule():
    shutil.rmtree(DIR, ignore_errors=True)


class RenderDiff(unittest.TestCase):
    def faults(self, *args):
        code, text = tool("render_diff.py", *args, "--json", DIR / "d.json")
        found = json.loads((DIR / "d.json").read_text(encoding="utf-8"))["faults"]
        self.assertEqual(code, int(bool(found)), text)
        return [f["text"] for f in found]

    def test_a_change_inside_its_range_passes_and_is_caught_without_one(self):
        new = clip(DIR / "card.mp4", CARD, audio=SOUND)
        self.assertEqual([], self.faults(OLD, new, "--changed", SPAN))
        found = self.faults(OLD, new)
        self.assertEqual(1, len(found), found)
        self.assertIn("20 frames differ between 1.67 and 2.33s", found[0])

    def test_another_encode_of_the_same_picture_passes(self):
        self.assertEqual([], self.faults(OLD, clip(DIR / "again.mp4", audio=SOUND, encode=("-crf", "20", "-preset", "medium"))))

    def test_a_shot_that_came_out_dark_is_named_and_restore_brings_it_back(self):
        dark = clip(DIR / "dark.mp4", f"{CARD},lutyuv=y=val*0.5:enable='gte(n,90)'", audio=SOUND)
        found = self.faults(OLD, dark, "--changed", SPAN)
        self.assertEqual(1, len(found), found)
        self.assertRegex(found[0], r"shot 3 \(3\.00-5\.00s\).*luma")
        out = DIR / "restored.mp4"
        self.assertEqual([], self.faults(OLD, dark, "--changed", SPAN, "--restore", out))
        self.assertIn("20 frames differ", self.faults(OLD, out)[0])     # the wanted change is still in

    def test_one_stray_frame_and_a_missing_frame_fail(self):
        stray = clip(DIR / "stray.mp4", "drawbox=x=20:y=20:w=30:h=20:c=white:t=fill:enable='eq(n,110)'", audio=SOUND)
        self.assertIn("1 frames differ between 3.67", self.faults(OLD, stray, "--changed", SPAN)[0])
        short = clip(DIR / "short.mp4", length=149 / FPS, audio=SOUND)
        self.assertIn("149 frames", " ".join(self.faults(OLD, short)))

    def test_a_change_in_the_sound_alone_fails(self):
        quiet = DIR / "quiet.mp4"
        ffmpeg("-i", OLD, "-c:v", "copy", "-af", "volume=0.4:enable='between(t,3.4,4.5)'", "-c:a", "aac", "-b:a", "192k", quiet)
        self.assertIn("the sound differs at 3.", self.faults(OLD, quiet)[0])
        self.assertEqual([], self.faults(OLD, quiet, "--changed", "3.3:4.6"))

    def test_an_excerpt_is_laid_in_and_every_other_frame_kept(self):
        piece, out = DIR / "piece.mp4", DIR / "patched.mp4"
        ffmpeg("-f", "lavfi", "-i", f"color=red:s=640x360:r={FPS}", "-frames:v", 10, "-pix_fmt", "yuv420p", piece)
        self.assertEqual([], self.faults(OLD, piece, "--at", 2.0, "--restore", out))
        found = self.faults(OLD, out)
        self.assertIn("10 frames differ between 2.00 and 2.33s", found[0])
        self.assertEqual("identical packets", json.loads((DIR / "d.json").read_text(encoding="utf-8"))["sound"])

    def test_overlapping_ranges_stop_the_run(self):
        self.assertEqual(1, tool("render_diff.py", OLD, OLD, "--changed", "1:2,1.5:3")[0])

    def test_preview_stills_against_the_file(self):
        stills = DIR / "snapshots"
        stills.mkdir()
        for k, t in enumerate((0.5, 2.5)):
            ffmpeg("-ss", t, "-i", OLD, "-frames:v", 1, stills / f"frame-0{k}-at-{t}s.png")
        self.assertEqual([], self.faults(OLD, "--stills", stills))
        frozen = clip(DIR / "frozen.mp4", "loop=loop=-1:size=1:start=0,trim=end_frame=150", audio=SOUND)
        self.assertIn("2.50s is not the preview's", " ".join(self.faults(frozen, "--stills", stills)))


if __name__ == "__main__":
    unittest.main()
