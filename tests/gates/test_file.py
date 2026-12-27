"""Faults of the encoded file (tools/av_qa.py): each check passes the good clip and fails its planted fault."""
import json
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media import LENGTH, WORDS, clip, ffmpeg, folder, plan, tool, voice, words_json  # noqa: E402


def setUpModule():
    global DIR, GOOD, MIX, SPOKEN
    DIR = folder()
    MIX = voice(DIR / "mix.wav")
    SPOKEN = words_json(DIR / "words.json")
    GOOD = clip(DIR / "good.mp4", audio=MIX)


def tearDownModule():
    shutil.rmtree(DIR, ignore_errors=True)


def sound(name, chain, source=None):
    """The good clip with its sound (or another file) run through an audio filter chain."""
    out = DIR / name
    ffmpeg("-i", GOOD, "-i", source or MIX, "-filter_complex", f"[1:a]{chain}[a]", "-map", "0:v", "-map", "[a]", "-c:v", "copy",
           "-c:a", "aac", "-b:a", "192k", out)
    return out


class FileGates(unittest.TestCase):
    def errors(self, video, *args):
        code, text = tool("av_qa.py", video, "--json", DIR / "a.json", *args)
        found = json.loads((DIR / "a.json").read_text(encoding="utf-8"))["errors"]
        self.assertEqual(code, 1 if found else 0, text)
        return found

    def one_error(self, says, video, *args):
        found = self.errors(video, *args)
        self.assertEqual(len(found), 1, found)
        self.assertIn(says, found[0])

    def test_the_good_clip_passes_everything(self):
        self.assertEqual([], self.errors(GOOD, "--expect-fps", 30, "--expect-size", "640x360", "--expect-duration", LENGTH,
                                         "--expect-frames", 150, "--max-seconds", 60, "--max-mb", 50, "--require-content-ends",
                                         "--voice", SPOKEN, "--mix", MIX))

    def test_a_damaged_file(self):
        ffmpeg("-i", GOOD, "-c", "copy", "-movflags", "+faststart", DIR / "whole.mp4")
        whole = (DIR / "whole.mp4").read_bytes()
        middle, hole = len(whole) // 2, len(whole) // 10   # a hole inside one frame decodes without an error
        for name, data in (("half.mp4", whole[:middle]),
                           ("holed.mp4", whole[:middle] + bytes(b ^ 0x5A for b in whole[middle:middle + hole]) + whole[middle + hole:])):
            (DIR / name).write_bytes(data)
            self.assertIn("damaged or cut off", " ".join(self.errors(DIR / name)))
        self.assertEqual([], self.errors(DIR / "whole.mp4"))

    def test_container_facts(self):
        for says, *args in (("fps", "--expect-fps", 60), ("size", "--expect-size", "1920x1080"), ("duration", "--expect-duration", 6),
                            ("frames", "--expect-frames", 151), ("the limit is 4s", "--max-seconds", 4),
                            ("the limit is 0.1 MB", "--max-mb", 0.1)):
            self.one_error(says, GOOD, *args)

    def test_black(self):
        black = clip(DIR / "black.mp4", "drawbox=c=black:t=fill:enable='between(t,2,2.4)'")
        self.one_error("black frames 2.0", black)
        self.assertEqual([], self.errors(black, "--plan", plan(DIR / "p.json", {"kind": "black", "from": 2.0, "to": 2.45})))

    def test_a_still_picture(self):
        still = clip(DIR / "still.mp4", "loop=loop=75:size=1:start=50,trim=end_frame=150")
        self.one_error("still picture", still)
        self.assertEqual([], self.errors(still, "--plan", plan(DIR / "p.json", {"kind": "hold", "from": 1.6, "to": 4.3})))

    def test_an_opening_that_is_only_a_background(self):
        bare = clip(DIR / "bare.mp4", "drawbox=c=0x203040:t=fill:enable='lt(n,5)'")
        self.one_error("opening frame is background-only", bare, "--require-content-ends")

    def test_a_planned_fade_moves_the_opening_check_past_it(self):
        fade = clip(DIR / "fade.mp4", "fade=t=in:st=0:d=0.4")
        self.assertEqual([], self.errors(fade, "--require-content-ends", "--plan",
                                         plan(DIR / "p.json", {"kind": "fade", "from": 0, "to": 0.5})))

    def test_a_click_at_a_join(self):
        self.one_error("click", sound("click.mp4", "aeval='if(eq(n,150000),0.95,val(0))',aformat=channel_layouts=mono"))

    def test_a_long_silence(self):
        quiet = sound("quiet.mp4", "volume=0:enable='between(t,1.2,3.4)'")
        self.one_error("silence 1.", quiet)
        self.assertEqual([], self.errors(quiet, "--allow-silence", "0.9:3.6"))

    def test_a_voice_that_is_missing_or_silent(self):
        ffmpeg("-i", GOOD, "-an", "-c:v", "copy", DIR / "mute.mp4")
        self.one_error("no audio track", DIR / "mute.mp4", "--voice", SPOKEN)
        self.assertIn("the voice is silent", " ".join(self.errors(sound("hush.mp4", "volume=-70dB"), "--voice", SPOKEN)))

    def test_a_sentence_that_dropped_out(self):
        long = [(0.4 + k * 0.4, 0.8 + k * 0.4, f"w{k}") for k in range(10)]
        source = voice(DIR / "long.wav", long, bed=0.0005)   # exact digital silence sends ffmpeg's AAC encoder into a loop
        spoken = words_json(DIR / "long.json", long)
        self.assertEqual([], self.errors(sound("whole.mp4", "anull", source), "--voice", spoken))
        self.assertIn("no voice at", " ".join(self.errors(
            sound("hole.mp4", "volume=0:enable='between(t,1.6,3.4)'", source), "--voice", spoken)))

    def test_the_middle_of_the_audio_slipping_by_100_ms(self):
        # Equal length, same start and end: only a correlation along the file sees it.
        slipped = sound("slip.mp4", "asplit=3[x][y][z];[x]atrim=0:1.6[p];[y]atrim=1.5:3.2,asetpts=PTS-STARTPTS[q];"
                                    "[z]atrim=3.3:5,asetpts=PTS-STARTPTS[r];[p][q][r]concat=n=3:v=0:a=1")
        found = self.errors(slipped, "--mix", MIX)
        self.assertTrue(found and all("100 ms late" in f for f in found), found)

    def test_another_mix_in_the_file(self):
        other = voice(DIR / "other.wav", [(a + 0.17, b + 0.1, w) for a, b, w in WORDS][::2], bed=0.05)
        self.assertIn("not the mix", " ".join(self.errors(GOOD, "--mix", other)))

    def test_two_takes_that_should_differ(self):
        self.one_error("identical", GOOD, "--must-differ", GOOD)
        self.assertEqual([], self.errors(GOOD, "--must-differ", clip(DIR / "b.mp4", "eq=brightness=0.05")))

    def test_the_tool_names_the_full_report_and_never_says_pass(self):
        _, text = tool("av_qa.py", GOOD)
        self.assertIn("verify_report.py", text)
        self.assertNotIn("PASS", text)


if __name__ == "__main__":
    unittest.main()
