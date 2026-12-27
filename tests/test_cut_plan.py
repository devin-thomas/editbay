"""cut_plan: what comes out, what stays, and that one decision moves nothing else. Synthetic voice, no ASR model."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from cut_media import transcript, tool, video, voice, wav

cp = tool("cut_plan")


def seconds(edl):
    return [(k["in"], k["out"]) for k in edl["keep"] if "in" in k]


class Plan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.heard = []
        self.addCleanup(setattr, cp, "asr_backend", cp.asr_backend)
        cp.asr_backend = lambda *a: ("fake", lambda x: self.heard.pop(0) if self.heard else [])

    def plan(self, *args):
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out):
            cp.main([str(x) for x in args])
        return json.loads((self.dir / "cut/edl.json").read_text(encoding="utf-8"))

    def source(self, words, seconds_, spans=None, noise=(), name="take", picture=None):
        a = wav(self.dir / f"{name}.wav", voice(spans or [(s, e) for s, e, _ in words], seconds_, noise=noise))
        media = a if picture is None else video(self.dir / f"{name}.mov", a, seconds_, 5, picture=picture)
        return media, transcript(self.dir / f"{name}.json", words)

    def make(self, words, seconds_, *args, **kw):
        media, words = self.source(words, seconds_, **kw)
        return self.plan(words, "--media", media, "--out", self.dir / "cut", *args)

    def again(self, *args):
        return self.plan("--replan", self.dir / "cut/edl.json", *args)

    def keep_list(self):
        return (self.dir / "cut/KEEP-LIST.md").read_text(encoding="utf-8")


class Fillers(Plan):
    def test_a_filler_with_a_pause_on_both_sides_is_cut(self):
        edl = self.make([(0.3, 0.7, "so"), (1.0, 1.3, "um"), (1.6, 2.0, "this"), (2.05, 2.5, "works.")], 3)
        self.assertEqual([r["text"] for r in edl["remove"] if r["reason"] == "filler"], ["um"])
        self.assertEqual(edl["left_in"], [])

    def test_a_filler_run_into_its_neighbours_stays_and_is_listed(self):
        edl = self.make([(0.3, 0.7, "so"), (0.7, 1.0, "um"), (1.0, 1.4, "this"), (1.4, 1.9, "works.")], 2.4, spans=[(0.3, 1.9)])
        self.assertNotIn("filler", " ".join(r["reason"] for r in edl["remove"]))
        self.assertEqual(edl["left_in"][0]["word"], "um")
        self.assertIn("'um' runs into 'so this'", self.keep_list())

    def test_an_appended_take_gets_the_same_filler_pass(self):
        outro, words = self.source([(0.3, 0.9, "thanks"), (1.3, 1.9, "um"), (2.3, 2.9, "bye.")], 3.4, name="outro")
        edl = self.make([(0.3, 0.7, "hello"), (0.75, 1.2, "there.")], 1.8, "--append", f"{outro}={words}")
        cut = [r for r in edl["remove"] if r["text"] == "um"]
        self.assertEqual(cut[0]["source"], "../outro.wav")
        self.assertEqual([k.get("source") for k in edl["keep"]], [None, "../outro.wav", "../outro.wav"])
        words = json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))
        self.assertEqual([w["text"] for w in words], ["hello", "there.", "thanks", "bye."])


class LongWords(Plan):
    WORDS = [(0.3, 0.68, "change"), (0.72, 3.14, "lives"), (3.2, 3.6, "forever.")]

    def test_a_long_word_is_read_again_and_its_hidden_take_joins_the_plan(self):
        self.heard = [[(0.15, 0.55, "change"), (0.6, 1.05, "lives")]]
        edl = self.make(self.WORDS, 4.2, spans=[(0.3, 0.68), (0.72, 1.1), (2.1, 3.0), (3.2, 3.6)])
        self.assertEqual([(x["word"], x["heard"]) for x in edl["listen"]], [("lives", "change lives")])
        self.assertIn("## Listen here", self.keep_list())
        words = json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))
        self.assertEqual([w["text"] for w in words], ["change", "lives", "change", "lives", "forever."])
        self.assertTrue(any(r["reason"].startswith("dead air") for r in edl["remove"]))  # the pause it hid is cut too

    def test_a_second_reading_that_runs_into_the_next_word_does_not_double_it(self):
        self.heard = [[(0.15, 0.55, "lives"), (0.6, 1.0, "forever.")]]
        self.make([(0.3, 0.68, "change"), (0.72, 2.9, "lives"), (2.5, 2.9, "forever.")], 3.6, spans=[(0.3, 0.68), (0.72, 1.1), (2.0, 2.4), (2.45, 2.9)])
        words = json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))
        self.assertEqual([w["text"] for w in words], ["change", "lives", "lives", "forever."])

    def test_a_word_of_normal_length_is_not_listed(self):
        edl = self.make([(0.3, 0.68, "change"), (0.72, 1.1, "lives"), (1.15, 1.6, "forever.")], 2.2)
        self.assertEqual(edl["listen"], [])

    def test_a_word_the_transcript_dropped_between_words_comes_back(self):
        self.heard = [[(0.15, 0.6, "now"), (0.65, 1.0, "back")]]
        edl = self.make([(0.3, 0.8, "one."), (4.0, 4.5, "two.")], 5, spans=[(0.3, 0.8), (2.0, 2.85), (4.0, 4.5)])
        words = json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))
        self.assertEqual([w["text"] for w in words], ["one.", "now", "back", "two."])
        self.assertEqual(edl["decide"], [])

    def test_a_voice_nobody_can_transcribe_is_a_decision_not_a_cut(self):
        edl = self.make([(0.3, 0.8, "one."), (4.0, 4.5, "two.")], 5, spans=[(0.3, 0.8), (2.0, 2.85), (4.0, 4.5)])
        self.assertIn("voice with no words", edl["decide"][0]["why"])
        self.assertTrue(any(a <= 2.0 and b >= 2.85 for a, b in seconds(edl)))


class DeadAir(Plan):
    WORDS = [(0.3, 1.3, "watch"), (1.4, 2.4, "this."), (13.0, 14.0, "done"), (14.1, 15.0, "now.")]
    STILL = "color=c=0x202020:s=640x360:r=5"
    # Typing: from 3 s on, eight more pixels of text a second appear on one line.
    TYPING = ("color=c=0x202020:s=640x360:r=5,geq=lum='if(between(Y,100,112)*lt(X,40+40*clip(floor(T-3),0,9))*gt(X,40)*lt(mod(X,8),5),220,32)'"
              ":cb=128:cr=128")

    def test_silent_typing_stays_until_somebody_decides(self):
        edl = self.make(self.WORDS, 16, picture=self.TYPING)
        self.assertEqual(edl["stats"]["picture"], "screen")
        self.assertIn("picture moves", edl["decide"][0]["why"])
        self.assertTrue(any(a <= 2.4 and b >= 13.0 for a, b in seconds(edl)))
        cut = self.again("--cut", edl["decide"][0]["id"])
        self.assertEqual(cut["decide"], [])
        self.assertLess(cut["stats"]["cut_s"], edl["stats"]["cut_s"] - 9)

    def test_dead_air_over_a_still_screen_is_cut(self):
        edl = self.make(self.WORDS, 16, picture=self.STILL)
        self.assertEqual(edl["decide"], [])
        self.assertTrue(any(r["out"] - r["in"] > 9 for r in edl["remove"]))
        self.assertIn("## Longest removals", self.keep_list())

    def test_a_camera_picture_does_not_hold_dead_air(self):
        edl = self.make(self.WORDS, 16, picture="testsrc2=s=320x180:r=5,noise=alls=40:allf=t")
        self.assertEqual(edl["stats"]["picture"], "camera")
        self.assertTrue(any(r["out"] - r["in"] > 9 for r in edl["remove"]))

    def test_a_laugh_in_a_pause_is_a_decision(self):
        words = [(0.3, 0.8, "punchline."), (2.3, 2.8, "anyway.")]
        edl = self.make(words, 3.4, noise=[(1.2, 1.7)])
        self.assertIn("holds a sound", edl["decide"][0]["why"])
        self.assertFalse(any(r["in"] < 1.2 < r["out"] for r in edl["remove"]))

    def test_keep_gap_sets_the_pause_that_is_left(self):
        words = [(0.3, 0.8, "one."), (3.0, 3.5, "two.")]
        for gap in (0.24, 0.6):
            edl = self.make(words, 4, "--keep-gap", gap)
            (a, b), (c, d) = seconds(edl)
            self.assertAlmostEqual((b - 0.8) + (3.0 - c), gap, delta=0.09)


class Decisions(Plan):
    # five sentences with long pauses between them and one filler
    WORDS = [(0.3, 0.8, "one."), (2.5, 3.0, "two."), (3.4, 3.7, "um"), (4.1, 4.6, "three."), (7.0, 7.5, "four."), (10.0, 10.5, "five.")]

    def test_restoring_one_removal_changes_only_that_removal(self):
        before = self.make(self.WORDS, 11)
        target = next(r for r in before["remove"] if r["text"] == "um")
        after = self.again("--restore", target["id"])
        self.assertEqual([r for r in before["remove"] if r["id"] != target["id"]], after["remove"])
        edges = lambda e: {x for k in seconds(e) for x in k}
        self.assertEqual(edges(before) - edges(after), {target["in"], target["out"]})
        self.assertEqual(edges(after) - edges(before), set())
        third = self.again("--restore", after["remove"][-1]["id"])  # decisions add up
        self.assertEqual(len(third["remove"]), len(before["remove"]) - 2)
        self.assertEqual(self.again("--cut", target["id"] + "," + after["remove"][-1]["id"])["remove"], before["remove"])

    def test_an_unknown_id_stops_and_names_the_ids_there_are(self):
        self.make(self.WORDS, 11)
        with self.assertRaisesRegex(SystemExit, "no removal r99; this plan has r1-r"):
            self.again("--restore", "r99")

    def test_a_decisions_file_from_the_review_page_is_applied(self):
        before = self.make(self.WORDS, 11)
        page = self.dir / "decisions.json"
        page.write_text(json.dumps({"restore": [before["remove"][1]["id"], before["remove"][2]["id"]], "cut": [], "takes": {}}), encoding="utf-8")
        after = self.again("--decisions", page)
        self.assertEqual(len(after["remove"]), len(before["remove"]) - 2)

    def test_a_decision_survives_an_edited_transcript(self):
        before = self.make(self.WORDS, 11)
        target = next(r for r in before["remove"] if r["text"] == "um")
        self.again("--restore", target["id"])
        words = [w for w in self.WORDS if w[2] != "um"]  # the filler is no longer a word, so its id is gone
        transcript(self.dir / "take.json", [(0.3, 0.8, "zero,")] + words[1:])
        after = self.again("--asr", "off")
        self.assertTrue(any(a <= 3.4 and b >= 3.7 for a, b in seconds(after)))

    def test_the_transcript_shows_removed_words_struck_through(self):
        edl = self.make(self.WORDS, 11)
        target = next(r["id"] for r in edl["remove"] if r["text"] == "um")
        self.assertIn(f"~~um~~ [{target}]", self.keep_list())


class Takes(Plan):
    WORDS = [(0.3, 0.5, "the"), (0.55, 0.9, "app"), (0.95, 1.4, "saves"), (1.45, 1.8, "tim-"),
             (3.0, 3.2, "the"), (3.25, 3.6, "app"), (3.65, 4.1, "saves"), (4.15, 4.6, "your"),
             (6.0, 6.2, "the"), (6.25, 6.6, "app"), (6.65, 7.1, "saves"), (7.15, 7.6, "time."), (7.9, 8.5, "Enjoy.")]

    def test_three_takes_are_one_group_and_any_of_them_can_be_used(self):
        edl = self.make(self.WORDS, 9, "--implicit-retakes", "apply")
        self.assertEqual([[t["used"] for t in g["takes"]] for g in edl["takes"]], [[False, False, True]])
        first = self.again("--use-take", "t1:1")
        self.assertEqual([t["used"] for t in first["takes"][0]["takes"]], [True, False, False])
        words = json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))
        self.assertEqual([w["text"] for w in words], ["the", "app", "saves", "tim-", "Enjoy."])
        with self.assertRaisesRegex(SystemExit, r"no take t1:4; this plan has t1 \(takes 1-3\)"):
            self.again("--use-take", "t1:4")

    def test_a_restart_inside_a_sentence_is_a_take(self):
        words = [(0.3, 0.5, "it"), (0.55, 0.9, "saves"), (0.95, 1.4, "your,"), (1.9, 2.1, "it"), (2.15, 2.5, "saves"), (2.55, 3.0, "your"), (3.05, 3.5, "work.")]
        edl = self.make(words, 4)
        self.assertEqual([t["words"] for t in edl["takes"][0]["takes"]], ["it saves your,", "it saves your work."])
        self.assertEqual(edl["suggested"][0]["text"], "it saves your,")

    def test_implicit_takes_are_only_suggested(self):
        edl = self.make(self.WORDS, 9)
        self.assertEqual(len(edl["suggested"]), 2)
        self.assertTrue(all(t["used"] for t in edl["takes"][0]["takes"]))


class Selects(Plan):
    WORDS = [(0.3, 0.8, "one"), (0.85, 1.3, "two."), (2.5, 3.0, "three"), (3.05, 3.5, "four.")]

    def selects(self, rows):
        path = self.dir / "selects.json"
        path.write_text(json.dumps(rows), encoding="utf-8")
        return path

    def test_a_select_carries_its_quote_reason_and_beat(self):
        s = self.selects([{"in": 2.5, "out": 3.5, "quote": "Three, four", "reason": "the claim", "beat": "hook"}, {"gap": 0.5, "label": "card"},
                          {"quote": "one two", "reason": "context"}])
        edl = self.make(self.WORDS, 4, "--selects", s)
        self.assertEqual((edl["keep"][0]["quote"], edl["keep"][0]["reason"], edl["keep"][0]["beat"]), ("Three, four", "the claim", "hook"))
        self.assertAlmostEqual(edl["keep"][2]["in"], 0.18, delta=0.05)  # found from the quote alone
        self.assertIn("hook / the claim", self.keep_list())

    def test_a_quote_that_is_not_in_the_range_stops_with_the_range_that_holds_it(self):
        s = self.selects([{"in": 0.3, "out": 1.3, "quote": "three four"}])
        with self.assertRaisesRegex(SystemExit, "says \"one two.\"; those words are at in 2.5, out 3.5"):
            self.make(self.WORDS, 4, "--selects", s)

    def test_selects_from_several_takes_share_one_edit_clock(self):
        self.source([(0.4, 0.9, "five"), (0.95, 1.4, "six.")], 2, name="b")
        s = self.selects([{"gap": 0.1}, {"in": 0.0, "out": 1.3, "quote": "one two"}, {"gap": 0.2},
                          {"source": "b.wav", "transcript": "b.json", "quote": "five six"}])
        edl = self.make([(0.1, 0.8, "one"), *self.WORDS[1:]], 4, "--selects", s, "--fps", 60, spans=[(0.4, 0.8), (0.85, 1.3), (2.5, 3.5)])
        words = json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))
        self.assertEqual(edl["fps"], 60)
        self.assertEqual([w["text"] for w in words], ["one", "two.", "five", "six."])
        first = edl["keep"][1]
        self.assertAlmostEqual(words[0]["start"], 0.1 + 0.4 - first["in"], delta=0.03)  # moved from 0.1 to where the sound starts

    def test_a_quote_is_found_across_a_filler(self):
        s = self.selects([{"quote": "three four"}])
        edl = self.make([(0.3, 0.8, "one."), (1.5, 2.0, "three"), (2.4, 2.7, "um"), (3.1, 3.6, "four.")], 4, "--selects", s)
        self.assertEqual(len(seconds(edl)), 2)  # and the filler inside it is cut

    def test_a_line_used_twice_keeps_its_words_twice(self):
        s = self.selects([{"quote": "three four"}, {"quote": "one two"}, {"quote": "three four"}])
        self.make(self.WORDS, 4, "--selects", s)
        words = json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))
        self.assertEqual([w["text"] for w in words], ["three", "four.", "one", "two.", "three", "four."])


class Edges(Plan):
    def test_an_edge_moves_to_where_keep_edges_puts_it(self):
        edl = self.make([(0.3, 0.8, "one."), (3.0, 3.5, "two.")], 4)
        out = edl["keep"][0]["out"]
        after = self.again("--edge", f"out@{out:.3f}=1.100")
        self.assertAlmostEqual(after["keep"][0]["out"], 1.1, delta=0.001)
        self.assertEqual(after["keep"][1], edl["keep"][1])
        self.assertEqual(self.again()["keep"], after["keep"])  # and stays there


class ShortPicture(Plan):
    def test_a_word_with_no_length_keeps_its_place_in_the_captions(self):
        self.make([(0.3, 0.8, "our"), (1.6, 1.6, "lives"), (1.6, 2.0, "forever.")], 2.6, spans=[(0.3, 0.8), (1.3, 2.0)])
        words = json.loads((self.dir / "cut/words.cut.json").read_text(encoding="utf-8"))
        self.assertEqual([w["text"] for w in words], ["our", "lives", "forever."])

    def test_audio_that_outlasts_the_picture_is_not_planned(self):
        a = wav(self.dir / "long.wav", voice([(0.3, 1.0), (1.2, 2.8)], 3))
        media = video(self.dir / "short.mov", None, 2, 30)
        from cut_media import ffmpeg
        ffmpeg("-i", media, "-i", a, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "pcm_s16le", self.dir / "both.mov")
        words = transcript(self.dir / "w.json", [(0.3, 1.0, "one"), (1.2, 2.8, "two")])
        edl = self.plan(words, "--media", self.dir / "both.mov", "--out", self.dir / "cut")
        self.assertEqual(edl["duration"], 2.0)
        self.assertEqual(edl["keep"][-1]["out"], 2.0)


if __name__ == "__main__":
    unittest.main()
