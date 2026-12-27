"""The caption command (tools/captions.py) and the delivery safe zone (tools/safe_zone.py). The grouping rules are tested in
the uppercut-caption-groups package."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import captions
import safe_zone


class CaptionCommandTests(unittest.TestCase):
    def test_burned_and_subtitle_lines_are_the_same(self):
        said = [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate("it was six .1 seconds. Then fifty percent".split())]
        with tempfile.TemporaryDirectory() as d:
            Path(d, "w.json").write_text(json.dumps(said), encoding="utf-8")
            r = subprocess.run([sys.executable, str(TOOLS / "captions.py"), f"{d}/w.json", "-o", f"{d}/c.srt", "-o", f"{d}/c.vtt"],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            for line in captions.group(said):
                for name in ("c.srt", "c.vtt"):
                    self.assertIn(line["text"], Path(d, name).read_text(encoding="utf-8"))
            self.assertIn("6.1 seconds", Path(d, "c.srt").read_text(encoding="utf-8"))

    def test_a_picture_that_is_not_there_is_named(self):
        self.assertEqual(captions.missing_icons({"icons": {"3 h": ["n/3.svg"]}}, tempfile.gettempdir()), ["n/3.svg"])


class SplitTests(unittest.TestCase):
    """A name the recogniser wrote as two tokens reads as one, however it was split."""
    def words(self, text):
        return [{"text": t, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, t in enumerate(text.split())]

    def lines(self, text, **options):
        return " ".join(line["text"] for line in captions.group(self.words(text), **options))

    def test_a_split_address_is_one_word(self):
        self.assertEqual(self.lines("find them at example .com."), "find them at example.com.")
        self.assertEqual(self.lines("put it in the .env file"), "put it in the .env file")

    def test_a_transcript_says_which_tokens_belong_together(self):
        with tempfile.TemporaryDirectory() as d:
            said = [[0, 0.3, " at", 1], [0.3, 0.6, " node", 1], [0.6, 0.8, ".js", 1], [0.8, 1.0, " and", 1], [1.0, 1.2, "/or", 1], [1.2, 1.5, " .env", 1]]
            Path(d, "t.json").write_text(json.dumps({"segments": [{"words": said}]}), encoding="utf-8")
            got = captions.load_words(f"{d}/t.json")
            self.assertEqual([w["text"] for w in got], ["at", "node.js", "and/or", ".env"])
            self.assertEqual((got[1]["start"], got[1]["end"]), (0.3, 0.8))

    def test_a_fix_applies_whatever_the_split(self):
        for said in ("go to exam ple.com. now", "go to example . com. now", "go to example.com. now", "go to example .com. now"):
            self.assertEqual(self.lines(said, fixes={"example.com": "Example.com"}), "go to Example.com. now")


class OptionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        said = [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate("You only need three tools".split())]
        (self.dir / "w.json").write_text(json.dumps(said), encoding="utf-8")

    def run_it(self, options, *args):
        (self.dir / "o.json").write_text(json.dumps(options), encoding="utf-8")
        r = subprocess.run([sys.executable, str(TOOLS / "captions.py"), str(self.dir / "w.json"), "-o", str(self.dir / "c.srt"), "--options",
                            str(self.dir / "o.json"), *args], capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr, (self.dir / "c.srt").read_text(encoding="utf-8") if r.returncode == 0 else ""

    def test_a_fix_that_matches_nothing_fails_and_names_the_closest_words(self):
        code, out, _ = self.run_it({"fixes": {"three tulls": "three tools!"}})
        self.assertEqual(code, 1)
        self.assertIn('"three tulls"', out)
        self.assertIn('"three tools" at 1.50 s', out)
        self.assertIn("o.json", out)
        self.assertNotIn("Traceback", out)

    def test_a_fix_written_against_the_caption_applies(self):
        self.assertIn("three tools", self.run_it({"fixes": {"3 tools": "three tools"}})[2])

    def test_a_fix_whose_words_are_right_already_passes(self):
        code, out, srt = self.run_it({"fixes": {"three tulls": "three tools"}, "numbers": "spoken"})
        self.assertEqual(code, 0, out)
        self.assertIn("three tools", srt)

    def test_numbers_are_the_projects_choice(self):
        self.assertIn("3 tools", self.run_it({})[2])
        self.assertIn("three tools", self.run_it({"numbers": "spoken"})[2])
        self.assertIn("three tools", self.run_it({}, "--numbers", "spoken")[2])
        self.assertEqual(json.loads((self.dir / "o.json").read_text(encoding="utf-8")), {"numbers": "spoken"})   # the other tools read it there
        code, out, _ = self.run_it({"numbers": "words"})
        self.assertEqual(code, 1)
        self.assertIn("numerals or spoken", out)


class SafeZoneTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        before = os.environ.get("EDITBAY_CONFIG")
        os.environ["EDITBAY_CONFIG"] = os.path.join(self.dir.name, "config.json")
        self.addCleanup(lambda: os.environ.pop("EDITBAY_CONFIG") if before is None else os.environ.update(EDITBAY_CONFIG=before))

    def test_text_under_the_button_rail_is_outside(self):
        zone = safe_zone.load(1080, 1920)
        self.assertEqual(zone.outside([130, 700, 880, 800]), "")
        self.assertIn("button rail", zone.outside([130, 860, 850, 900]))
        self.assertIn("bottom", zone.outside([130, 1200, 700, 1400]))

    def test_with_no_config_the_shipped_profiles_can_be_named(self):
        self.assertIn("shorts", safe_zone.profiles(self.dir.name))
        self.assertEqual(safe_zone.load(1080, 1920, "shorts", self.dir.name).name, "shorts")

    def test_the_delivery_profile_sets_the_zone_at_any_size(self):
        Path(os.environ["EDITBAY_CONFIG"]).write_text(json.dumps({"delivery_profiles": {
            "$comment": "words", "tall": {"width": 1080, "height": 1920, "safe_zone": {"top": 0.1, "bottom": 0.2, "left": 0.05, "right": 0.15}}}}), encoding="utf-8")
        self.assertEqual(safe_zone.load(540, 960).box, (27, 96, 459, 768))
        self.assertEqual(safe_zone.load(1920, 1080).name, "landscape")

    def test_a_projects_own_profile_sets_the_zone_for_its_build_and_its_check(self):
        project = Path(self.dir.name, "film")
        (project / "hf").mkdir(parents=True)
        tall = lambda top: {"delivery_profiles": {"tall": {"width": 1080, "height": 1920, "safe_zone": {"top": top}}}}
        Path(os.environ["EDITBAY_CONFIG"]).write_text(json.dumps(tall(0.1)), encoding="utf-8")
        (project / "editbay.json").write_text(json.dumps(tall(0.2)), encoding="utf-8")
        self.assertEqual(safe_zone.load(1080, 1920, project=project / "hf").box[1], 384)
        self.assertEqual(safe_zone.load(1080, 1920, project=project).box[1], 384)
        self.assertEqual(safe_zone.load(1080, 1920, project=self.dir.name).box[1], 192)
        named = Path(self.dir.name, "named.json")
        named.write_text(json.dumps(tall(0.3)), encoding="utf-8")
        self.assertEqual(safe_zone.load(1080, 1920, "tall", project, str(named)).box[1], 576)


if __name__ == "__main__":
    unittest.main()
