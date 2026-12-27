"""The beat sheet's checks (tools/beats_check.py): read time, cover, sources, anchors, gaps, clips, the built page."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import beats_check as bc
from ffpin import FFMPEG

CARD = {"title": "Get the free starter kit", "subtitle": "Make your first working app today with your own agent, step by step, then show it to someone you know"}


def clip(path, seconds, color="red"):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={color}:s=160x90:r=30:d={seconds}",
                    "-pix_fmt", "yuv420p", str(path)], check=True)


class SheetCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.speech = "so the new model is fast and the old model is slow but it works on every phone you own today".split()

    def check(self, cues, *args, brand=None, words=None, **sheet):
        words = [{"text": w, "start": round(i * 0.5, 2), "end": round(i * 0.5 + 0.4, 2)} for i, w in enumerate(words or self.speech)]
        self.write("words.json", words)
        self.write("beats.json", {"words": "words.json", "duration": 20.0, "fps": 60, "min_read": 1.0, "cues": cues, **sheet})
        self.write("brand.json", brand or {})
        r = subprocess.run([sys.executable, str(TOOLS / "beats_check.py"), str(self.dir / "beats.json"), "--brand", str(self.dir / "brand.json"),
                            *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertNotIn("Traceback", r.stderr)
        self.out = r.stdout + r.stderr
        return r.returncode

    def write(self, name, data):
        (self.dir / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def cue(self, ident="C01", at=1.0, hold=3.0, kind="side-card", zone="left", **more):
        return {"id": ident, "at": at, "hold": hold, "kind": kind, "zone": zone, "content": {"title": "the plan"}, **more}


class ReadTimeTests(SheetCase):
    def test_a_wordy_card_held_two_seconds_fails_with_the_hold_it_needs(self):
        self.assertEqual(self.check([self.cue(kind="takeover", zone="full", hold=2.0, content=CARD)]), 1)
        self.assertIn('"hold_min": 7.5', self.out)
        self.assertEqual(self.check([self.cue(kind="takeover", zone="full", hold=2.0, hold_min=7.5, content=CARD)]), 0, self.out)

    def test_contact_details_and_calls_to_action_need_five_seconds(self):
        for more in ({"content": {"title": "Follow @studio", "subtitle": "studio.example.com"}}, {"role": "cta"}):
            self.assertEqual(self.check([self.cue(hold=2.5, **more)]), 1, more)
            self.assertIn("contact card", self.out)
            self.assertEqual(self.check([self.cue(hold=5.0, **more)]), 0, self.out)

    def test_a_flash_is_one_to_three_words(self):
        self.assertEqual(self.check([self.cue(hold=0.3, flash=True, content={"title": "go"})]), 0, self.out)
        self.assertEqual(self.check([self.cue(hold=0.3, flash=True, content=CARD)]), 1)

    def test_three_texts_entering_within_a_second_warn(self):
        cues = [self.cue(f"C{i}", at=1 + i * 0.3, zone=z) for i, z in enumerate(("left", "right", "top"))]
        self.check(cues)
        self.assertIn("3 texts enter within 1 s", self.out)


class CoverTests(SheetCase):
    def panel(self, start, hold):
        self.write("shot.png", "picture")
        return {"id": "SHOT", "at": start, "hold": hold, "kind": "image-panel", "zone": "full", "content": {"src": "shot.png"}}

    def test_a_full_frame_card_over_full_frame_footage_fails(self):
        card = self.cue("CARD", at=1.0, hold=2.0, kind="takeover", zone="full")
        self.assertEqual(self.check([self.panel(1.0, 2.0), card]), 1)
        self.assertIn("SHOT: seen for 0.00s under the full-frame CARD", self.out)
        self.assertEqual(self.check([self.panel(1.0, 2.0), dict(card, at=3.0)]), 0, self.out)

    def test_footage_that_flashes_back_after_the_card_fails(self):
        card = self.cue("CARD", at=3.0, hold=2.0, kind="takeover", zone="full")
        self.assertEqual(self.check([self.panel(1.0, 4.4), card]), 1)
        self.assertIn("flashes for 0.40s", self.out)
        self.assertIn("end SHOT at 3.00s", self.out)


class EndTests(SheetCase):
    """What the piece ends on is up on its last frame, and no cue runs past it."""

    def test_a_cue_that_runs_past_the_piece_fails_with_the_hold_that_fits(self):
        self.assertEqual(self.check([self.cue(at=15.0, hold=6.0)]), 1)
        self.assertIn('ERROR C01: ends at 21.00s, after the piece (20s), so the render cuts it off: set "hold": 5', self.out)
        self.assertEqual(self.check([self.cue(at=15.0, hold=5.0)]), 0, self.out)

    def test_a_contact_card_with_too_little_time_left_gets_an_earlier_start(self):
        self.assertEqual(self.check([self.cue(at=17.0, hold=6.0, role="cta")]), 1)
        self.assertIn("start it by 15.00s, or set the sheet's \"duration\" to 22.00", self.out)

    def test_a_last_card_that_leaves_before_the_last_frame_fails(self):
        self.assertEqual(self.check([self.cue(at=14.0, hold=5.5)]), 1)
        self.assertIn('leaves at 19.50s, before the last frame (20s), and the piece ends on it: set "hold": 6', self.out)
        self.assertEqual(self.check([self.cue(at=14.0, hold=6)]), 0, self.out)
        self.assertEqual(self.check([self.cue(at=4.0, hold=6)]), 0, self.out)   # a card in the middle comes and goes

    def test_the_request_says_what_to_end_on(self):
        folder = self.dir
        (folder / "EDIT.md").write_text('## The request\n\n| # | words | file | order |\n|---|---|---|---|\n'
                                        '| 5 | "End on the site name, example.com." | `a.mp4` | 1 |\n', encoding="utf-8")
        self.dir = folder / "beats"
        self.dir.mkdir()
        card = lambda title, hold: self.cue(at=10.0, hold=hold, content={"title": title}, source={"says": title, "from": "https://example.com"})
        self.assertEqual(self.check([card("example.com", 5.0)]), 1)
        self.assertIn('leaves at 15.00s, before the last frame (20s), and the piece ends on it: set "hold": 10', self.out)
        self.assertEqual(self.check([card("the plan", 10.0)]), 1)
        self.assertIn('the request ends on "example.com" and no cue shows it at the end', self.out)
        self.assertEqual(self.check([card("example.com", 10.0)]), 0, self.out)


class SourceTests(SheetCase):
    def test_a_number_without_a_source_fails(self):
        self.assertEqual(self.check([self.cue(content={"title": "80x faster"})]), 1)
        self.assertIn('"80x" is on screen and no source says it', self.out)

    def test_the_number_and_its_qualifier_match_the_source(self):
        source = {"says": "It is up to eight x faster than before", "from": "https://example.com"}
        self.assertEqual(self.check([self.cue(content={"title": "Up to 8x faster"}, source=source)]), 0, self.out)
        for claim, why in (("80x faster", "no source says it"), ("8x faster", 'keep "up to"')):
            self.assertEqual(self.check([self.cue(content={"title": claim}, source=source)]), 1)
            self.assertIn(why, self.out)

    def test_a_name_is_checked_and_the_creator_is_known(self):
        source = {"S1": {"says": "Claude Code runs in a terminal", "from": "notes.md"}}
        cue = self.cue(content={"title": "Claude Code", "subtitle": "with Ada Example"})
        self.assertEqual(self.check([cue]), 1)
        self.assertIn('"Claude Code" is on screen and no source names it', self.out)
        self.assertEqual(self.check([dict(cue, source="S1")], sources=source, brand={"creator": {"on_screen_name": "Ada Example"}}), 0, self.out)

    def test_a_source_file_has_to_contain_the_words(self):
        self.write("facts.md", "The test ran 12 times.\n")
        cue = self.cue(content={"title": "12 runs"}, source={"says": "ran 12 times", "from": "facts.md"})
        self.assertEqual(self.check([cue]), 0, self.out)
        cue["source"]["says"] = "ran 12 times and passed"
        self.assertEqual(self.check([cue]), 1)
        self.assertIn("facts.md does not contain", self.out)

    def test_custom_scenes_are_read_too(self):
        self.assertEqual(self.check([self.cue(kind="custom", content={"html": "<b>$2,500</b> an hour"})]), 1)
        self.assertIn('"$2,500"', self.out)

    def test_a_retired_claim_is_found_on_screen_and_in_the_voice(self):
        self.assertEqual(self.check([self.cue(content={"title": "the old model is slow"})], retired_claims=["old model is slow"]), 1)
        self.assertIn("still shows the retired claim", self.out)
        self.assertIn("the voice still says", self.out)

    def test_spoken_numbers_are_listed_for_checking(self):
        self.check([self.cue()], words="it is one hundred x faster".split())
        self.assertIn("| 0:01.00 | 100× | to find |", (self.dir / "BEATS.md").read_text(encoding="utf-8"))

    def test_a_name_the_creator_does_not_use_fails(self):
        brand = {"creator": {"on_screen_name": "Stage Name", "never_use_names": ["Legal Name"]}}
        self.assertEqual(self.check([self.cue(content={"title": "legal name"})], brand=brand), 1)
        self.assertIn('the creator is "Stage Name"', self.out)


class AnchorTests(SheetCase):
    def anchored(self, ident, anchor, **more):
        return {"id": ident, "anchor": anchor, "hold": 2, "kind": "side-card", "zone": "left", "content": {"title": "the plan"}, **more}

    def test_a_repeated_word_names_its_occurrence(self):
        self.assertEqual(self.check([self.anchored("C01", "model")]), 1)
        self.assertIn("said 2 times (1 at 1.50s, 2 at 4.50s)", self.out)
        self.assertEqual(self.check([self.anchored("C01", "model", occurrence=2)]), 0, self.out)

    def test_cues_that_run_backwards_warn(self):
        self.check([self.anchored("C01", "slow"), self.anchored("C02", "fast")])
        self.assertIn("C02: anchored at 2.50s, before C01", self.out)

    def test_cues_move_with_the_cut_list(self):
        cue = self.anchored("C01", "slow")
        self.check([cue])
        before = json.loads((self.dir / "beats.resolved.json").read_text(encoding="utf-8"))["cues"][0]["start"]
        self.write("edl.json", {"fps": 60, "keep": [{"in": 0, "out": 1.0}, {"in": 3.0, "out": 9.5}]})
        self.assertEqual(self.check([cue], edl="edl.json"), 0, self.out)
        after = json.loads((self.dir / "beats.resolved.json").read_text(encoding="utf-8"))["cues"][0]["start"]
        self.assertAlmostEqual(before - after, 2.0, places=2)

    def test_a_cue_lands_on_a_gesture(self):
        self.write("bob.json", {"extremes": [{"t": 2.5, "kind": "highest"}, {"t": 3.1, "kind": "lowest"}]})
        cue = {"id": "C01", "gesture": {"file": "bob.json", "kind": "lowest"}, "hold": 2, "kind": "custom", "zone": "full", "content": {}}
        self.write("grid.json", {"beats": [2.0, 3.0, 4.0]})
        self.assertEqual(self.check([cue], grid="grid.json"), 0, self.out)
        self.assertIn("+6 frames from the nearest beat", self.out)

    def test_the_named_moment_in_a_clip_lands_on_its_word(self):
        clip(self.dir / "x.mp4", 8)
        cue = self.anchored("C01", "slow", offset=-0.5, key_second=4.2, kind="image-panel", zone="right", content={"src": "x.mp4"})
        self.check([cue])
        c = json.loads((self.dir / "beats.resolved.json").read_text(encoding="utf-8"))["cues"][0]
        self.assertAlmostEqual(c["content"]["media_start"] + c["anchor_time"] - c["start"], 4.2, places=2)


class CoverageTests(SheetCase):
    def test_a_portrait_piece_with_a_three_second_gap_fails(self):
        cues = [self.cue("C01", 0, 8), self.cue("C02", 11, 9)]
        self.assertEqual(self.check(cues, size="1080x1920"), 1)
        self.assertIn("nothing on screen from 8.00s to 11.00s", self.out)
        self.assertEqual(self.check(cues, size="1920x1080"), 0, self.out)
        self.assertEqual(self.check([cues[0], dict(cues[1], at=10, hold=10)], size="1080x1920"), 0, self.out)

    def test_a_clip_shorter_than_its_cue_fails(self):
        clip(self.dir / "short.mp4", 3)
        cue = self.cue(kind="image-panel", hold=9, content={"src": "short.mp4"})
        self.assertEqual(self.check([cue]), 1)
        self.assertIn("would freeze for 6.00s", self.out)
        self.assertEqual(self.check([dict(cue, fill="loop")]), 0, self.out)
        self.assertEqual(self.check([dict(cue, hold=3)]), 0, self.out)

    def test_a_clip_or_picture_that_is_not_there_fails(self):
        for content in ({"src": "assets/clips/x.mp4"}, {"src": "x.png"}, {"title": "the plan", "icon": "logo.svg"}):
            self.assertEqual(self.check([self.cue(kind="image-panel", content=content)]), 1, content)
            self.assertIn(f"C01: {content.get('src') or content['icon']} is not there, looked in", self.out)
        self.assertEqual(self.check([self.cue(kind="image-panel", content={"src": "https://example.com/x.png"})]), 0, self.out)

    def test_the_cues_that_hide_a_jump_go_into_a_sheet(self):
        """cut/JUMPS.json as cut_render writes it."""
        import cut_render
        joins = [{"t": 3.0}, {"t": 5.0}, {"t": 8.0}, {"t": 9.0}]
        cues = cut_render.cover_cues([joins[0], joins[2], joins[3]], joins, 20)
        self.assertEqual(self.check(cues, "--strict", brand={}), 0, self.out)
        punch = cues[0]
        self.assertEqual(self.check([{"id": "J1", "kind": "punch-in", "at": 3.0, "hold": 2.0}], brand={}), 0, self.out)
        self.assertEqual(json.loads((self.dir / "beats.resolved.json").read_text(encoding="utf-8"))["cues"][0]["scale"], 1.12)
        self.assertEqual(self.check([dict(punch, scale=1.0)], brand={}), 1)
        self.assertIn("J1: a punch-in of 1.0 does not hide a jump", self.out)
        cover = {"id": "J2", "kind": "cover", "zone": "full", "at": 7.8, "hold": 1.7}
        self.check([punch], brand={})
        self.assertNotIn(punch["id"], (self.dir / "index.motion.json").read_text(encoding="utf-8"))   # nothing on the page has this id
        self.assertEqual(self.check([dict(punch, status="approved")], "--in", self.page("")), 0, self.out)
        self.assertEqual(self.check([cover]), 1)
        self.assertIn(f"{cover['id']}: a cover shows something: set content.src", self.out)
        clip(self.dir / "broll.mp4", 4)
        self.assertEqual(self.check([dict(cover, content={"src": "broll.mp4"})]), 0, self.out)

    def page(self, body):
        self.write("index.html", body)
        return self.dir / "index.html"

    def test_a_picture_that_returns_without_a_reason_warns(self):
        self.write("a.png", "a"), self.write("b.png", "b")
        shot = lambda ident, at, src: self.cue(ident, at, 3, kind="image-panel", content={"src": src})
        self.check([shot("A1", 0, "a.png"), shot("B1", 4, "b.png"), shot("A2", 8, "a.png")])
        self.assertIn("a.png returns 5s after A1", self.out)
        back = dict(shot("A2", 8, "a.png"), anchor="phone")
        self.check([shot("A1", 0, "a.png"), shot("B1", 4, "b.png"), {k: v for k, v in back.items() if k != "at"}])
        self.assertNotIn("returns", self.out)


class BuiltPageTests(SheetCase):
    def test_an_approved_cue_missing_from_the_build_fails(self):
        cues = [self.cue("C01", 1, 3, status="approved"), self.cue("C02", 8, 3, status="approved"), self.cue("C03", 5, 2, status="rejected")]
        self.write("index.html", '<div id="C01" class="clip" data-start="1" data-duration="3"></div>')
        page = self.dir / "index.html"
        self.assertEqual(self.check(cues, "--in", page), 1)
        self.assertIn("C02: approved for 8.00-11.00s and not in", self.out)
        self.assertEqual(self.check(cues, "--in", page, "--window", "0:6"), 0, self.out)
        resolved = json.loads((self.dir / "beats.resolved.json").read_text(encoding="utf-8"))
        self.assertEqual([c["id"] for c in resolved["cues"]], ["C01", "C02"])

    def test_the_sheet_shows_each_cue_beside_its_words(self):
        from PIL import Image
        clip(self.dir / "r.mp4", 6, "blue")
        self.check([self.cue("C01", 1, 2), self.cue("C02", 3, 2)], "--shown", self.dir / "r.mp4", "--shown-out", self.dir / "shown.jpg")
        with Image.open(self.dir / "shown.jpg") as im:
            r, g, b = im.convert("RGB").getpixel((60, 60))
            self.assertGreater(b, 200)
            strip = im.convert("L").crop((6, 210, 366, 300))
            self.assertLess(strip.getextrema()[0], 80)  # the words are printed under the picture


class RuleTests(unittest.TestCase):
    def test_qualifiers_and_units(self):
        says = [{"says": "about 1,200 users and 50% off", "from": "x"}]
        self.assertEqual(bc.check_facts(["around 1200 users", "50% off"], says, []), [])
        self.assertEqual(len(bc.check_facts(["1,200 users", "50x"], says, [])), 2)

    def test_the_order_of_steps_is_not_a_claim(self):
        self.assertEqual(bc.check_facts(["Step 2: Record it", "3. Send it"], [], []), [])
        self.assertEqual(len(bc.check_facts(["Step 2: 40 takes"], [], [])), 1)

    def test_slogans(self):
        self.assertTrue(bc.slogan("Make the cut. Keep the proof."))
        self.assertFalse(bc.slogan("How the cut is made"))
        self.assertFalse(bc.slogan("The recorder saves one file. It keeps every take you made in order."))


if __name__ == "__main__":
    unittest.main()
