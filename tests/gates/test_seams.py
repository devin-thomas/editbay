"""Where two parts of editbay meet: what one tool, skill or config writes is what the one command reads."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report_project as rp  # noqa: E402
from report_project import failing, project, render, start as setUpModule, stop as tearDownModule, verify  # noqa: E402,F401
from media import ROOT, TOOLS, WORDS, clip  # noqa: E402
sys.path.insert(0, str(ROOT / "tests"))
from test_leak_check import test_font as a_font  # noqa: E402

import edit_brief  # noqa: E402
import edit_project  # noqa: E402
import share  # noqa: E402
import verify_report  # noqa: E402

LINE = "Narrated with a voice model trained on the creator's own voice."
PAGE = ('<div data-composition-id="main" data-width="640" data-height="360" data-fps="30" data-duration="5">'
        '<video id="base" src="assets/talk.mp4"></video><div id="cap0" class="clip cap-line"></div><audio id="mix" src="assets/mix.wav"></audio></div>')


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def gate(name):
    return next(g for g in verify_report.GATES if g.name == name)


class SeamCase(unittest.TestCase):
    """One 5 s render, looked at in a fresh project folder for each test."""

    @classmethod
    def setUpClass(cls):
        cls.shared = clip(rp.DIR / f"{cls.__name__}.mp4", audio=rp.SOUND)

    def setUp(self):
        self.user = rp.DIR / f"{self.id()}.user.json"
        patch = mock.patch.dict(os.environ, {"EDITBAY_CONFIG": str(self.user)})
        patch.start()
        self.addCleanup(patch.stop)
        self.root = rp.DIR / self.id()
        self.root.mkdir()

    def look(self, brief="# EDIT: t\n", **files):
        write(self.root / "EDIT.md", brief)
        for name, data in files.items():
            write(self.root / name.replace("__", "/").replace("_json", ".json").replace("_txt", ".txt").replace("_html", ".html"), data)
        return edit_project.Project(self.shared, root=self.root)

    def run_on(self, brief="# EDIT: t\n", **files):
        self.look(brief, **files)
        return verify_report.Run(self.shared, str(self.root / "qa"), SimpleNamespace(min=None, heard=None), root=self.root)


class PrivateWords(unittest.TestCase):
    def test_a_render_that_shows_a_word_from_privacy_txt_fails(self):
        font = a_font().replace("\\", "/").replace(":", "\\:")
        for name, shown, code in (("told", "project zanzibar", 1), ("clean", "project notes", 0)):
            root = project(f"private-{name}")
            write(root / "privacy.txt", "# the client's code name\nzanzibar\n")
            video = render(root, f"drawtext=fontfile='{font}':text='{shown}':fontsize=40:fontcolor=black:x=60:y=60:box=1:boxcolor=white:boxborderw=16:"
                                 "enable='between(t,2,2.3)'")
            got, text, report = verify(video)
            self.assertEqual((got, failing(report)), (code, ["leak"] if code else []), text)


class Config(SeamCase):
    PROFILES = {"talk": {"width": 640, "height": 360, "fps": 30, "target_lufs": -18}}

    def test_the_projects_words_and_the_users_are_both_looked_for(self):
        mine = write(rp.DIR / "always.txt", "home street")
        write(self.user, {"privacy_patterns": str(mine)})
        found = self.look(privacy_txt="zanzibar").patterns
        self.assertEqual([Path(p).name for p in found], ["privacy.txt", "always.txt"])
        args = []
        with mock.patch.object(verify_report, "run_tool", lambda *a: (args.extend(map(str, a)), (0, "ok"))[1]):
            gate("leak").check(self.run_on())
        self.assertEqual(args.count("--patterns"), 2)

    def test_a_project_file_with_one_key_keeps_the_users_profiles(self):
        write(self.user, {"delivery_profiles": self.PROFILES, "tts": {"default_voice": "stock"}})
        p = self.look(editbay_json={"video_generation": "api"})
        self.assertEqual((p.profile_name, p.profile["target_lufs"], p.config["video_generation"]), ("talk", -18, "api"))
        cfg, path = share.load_config(None, str(self.root))
        self.assertEqual((cfg["delivery_profiles"], cfg["video_generation"]), (self.PROFILES, "api"))
        self.assertEqual(share.load_config(path, str(self.root))[0], cfg)   # what deliver.py hands to verify_report.py

    def test_a_named_config_wins_over_both(self):
        write(self.user, {"delivery_profiles": self.PROFILES, "video_generation": "request"})
        write(self.root / "editbay.json", {"video_generation": "api"})
        named = write(rp.DIR / "named.json", {"video_generation": "named"})
        cfg = edit_project.Project(self.shared, root=self.root, config=str(named)).config
        self.assertEqual((cfg["video_generation"], cfg["delivery_profiles"]), ("named", self.PROFILES))
        with self.assertRaisesRegex(SystemExit, "no config at"):
            edit_project.Project(self.shared, root=self.root, config="nowhere.json")

    def test_without_any_profile_the_shipped_ones_give_the_loudness(self):
        p = self.look(editbay_json={"video_generation": "api"})
        self.assertEqual((p.profile["target_lufs"], p.profile["width"]), (-14, 0))
        self.assertNotIn("gpu_host", p.config)

    def test_the_default_brand_stands_in_when_the_brief_names_none(self):
        write(self.user, {"brand_default": "neutral"})
        self.assertEqual(Path(self.look().brand).name, "neutral.json")
        self.assertIsNone(self.look("- Brand: somebody-else\n").brand)

    def test_the_example_config_shows_every_key_the_tools_read(self):
        shown = json.loads((ROOT / "config/config.example.json").read_text(encoding="utf-8"))
        self.assertLessEqual({"brand_default", "privacy_patterns", "checkouts"}, set(shown))
        brand = json.loads((ROOT / "brands/_template.json").read_text(encoding="utf-8"))
        self.assertLessEqual({"thumbnail", "looks", "type_scale_px_1920x1080"}, set(brand))
        self.assertLessEqual({"disclosure", "disclosure_on_screen"}, set(brand["voice"]))
        self.assertIn("line", brand["palette"])
        self.assertIn("min_phone_readable_9x16", brand["type_scale_px_1080p"])


class Brief(SeamCase):
    REQUEST = '| 1 | "Use our brand colours and the style of the last reel." | renders/r.mp4 | 1 |\n'
    PROFILES = {"reel": {"width": 640, "height": 360, "target_lufs": -14}, "explainer": {"width": 640, "height": 360, "target_lufs": -16},
                "shorts": {"width": 360, "height": 640, "target_lufs": -14}}

    def test_brand_and_style_come_from_their_fields_and_not_from_the_request(self):
        p = self.look(self.REQUEST + "- Brand: neutral\n- Style: style-craft-reel\n")
        self.assertEqual(Path(p.brand or "").name, "neutral.json")
        self.assertEqual(Path(p.style or "").parts[-2:], ("style-craft-reel", "acceptance.json"))
        self.assertEqual(Path(self.look("- **Brand.** neutral\n").brand or "").name, "neutral.json")
        self.assertIsNone(self.look("- Brand:\n- neutral\n").brand)   # an empty field is empty

    def test_the_brief_names_the_delivery_profile(self):
        write(self.user, {"delivery_profiles": self.PROFILES})
        for brief, name in (("- Style: style-craft-reel\n- Delivery profile: explainer\n", "explainer"),
                            ("- Delivery profile: shorts, explainer\n", "explainer"), ("One explainer.\n- Style: style-craft-reel\n", "explainer")):
            self.assertEqual(self.look(brief).profile_name, name, brief)
        self.assertEqual(self.look(beats__beats_json={"profile": "explainer"}).profile_name, "explainer")
        with self.assertRaisesRegex(SystemExit, "no delivery profile 'explaner'.*reel, explainer, shorts"):
            self.look("- Delivery profile: explaner\n")

    def test_a_disclosure_that_narration_json_puts_on_screen_is_required_there(self):
        rules = lambda placement, **more: {"sentences": [], "disclosure": {"default": {"text": LINE, "placement": placement}, **more}}
        spoken = lambda brief, rule: self.look(brief, narration__narration_json=rule).disclosure()
        self.assertEqual(spoken("- Voice: creator. Disclosure on screen\n", rules("description")), LINE)
        self.assertEqual(spoken("# EDIT\n", rules("screen")), LINE)
        self.assertEqual(spoken("# EDIT\n", rules("description", tiktok={"text": "Voice model.", "placement": "screen"})), "Voice model.")
        self.assertIsNone(spoken("# EDIT\n", rules("description")))
        self.assertIsNone(spoken("# EDIT\n", {"sentences": [], "disclosure": None}))

    def test_the_template_has_the_fields_the_tools_read(self):
        self.assertRegex(edit_brief.TEMPLATE, r"(?m)^- Delivery profile:$")
        self.assertRegex(edit_brief.TEMPLATE, r"(?m)^- Render budget: 3$")


class ProjectConfig(SeamCase):
    def test_a_project_without_a_user_config_is_read_by_every_tool(self):
        """editbay.json alone: the shipped profiles, the logo folders and a voice; the user's other voices stay."""
        import brand_logos, safe_zone, voice_profile
        write(self.root / "editbay.json", {"logo_dirs": ["art"], "tts": {"default_voice": "mine", "voices": {"mine": {"engine": "say"}}}})
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        self.assertEqual(safe_zone.load(1080, 1920, "shorts").name, "shorts")
        self.assertEqual([p.name for p in brand_logos.logo_dirs([])], ["art"])
        self.assertEqual(voice_profile.read_settings()["tts"]["default_voice"], "mine")
        write(self.user, {"tts": {"default_voice": "old", "voices": {"old": {"engine": "hyperframes"}}}})
        tts = voice_profile.read_settings()["tts"]
        self.assertEqual((tts["default_voice"], set(tts["voices"])), ("mine", {"mine", "old"}))


class Repairs(SeamCase):
    def test_a_note_answered_with_a_question_does_not_block(self):
        notes = rp.DIR / "asked.json"
        check = lambda **n: verify_report.check_notes(SimpleNamespace(notes=write(notes, [{"id": "a", "state": "open", "words": "slower", **n}]))).faults
        self.assertEqual([], check(question="Slower from which second?"))
        self.assertTrue(check())

    def test_the_text_check_and_its_fix_use_the_same_profile_brand_and_beats(self):
        write(self.user, {"delivery_profiles": Brief.PROFILES})
        run = self.run_on("- Delivery profile: explainer\n- Brand: neutral\n", hf__index_html=PAGE, beats__beats_json={"cues": []})
        args = []
        with mock.patch.object(verify_report, "run_tool", lambda *a: (args.extend(map(str, a)), (0, "ok"))[1]):
            gate("text").check(run)
        fix = gate("text").fix(run)
        for told in (" ".join(args), fix):
            self.assertIn("--profile explainer", told)
            self.assertIn(f"--config {self.user}", told)
            self.assertIn(f"--brand {run.brand}", told)
        self.assertIn(f"--beats {self.root / 'beats' / 'beats.json'}", fix)

    def test_burned_captions_are_held_against_the_frames_and_the_face(self):
        """The gate runs on every page with burned captions, and its fix builds them again with the face map."""
        words = [{"text": t, "start": a, "end": b} for a, b, t in WORDS]
        faces = {"keep_clear": [0.3, 0.6, 0.7, 0.9], "samples": [], "video": str(self.shared)}
        run = self.run_on(hf__index_html=PAGE, beats__beats_json={"cues": []}, narration__words_json=words, **{"media__a.faces_json": faces})
        self.assertTrue(gate("caption-look").when(run))
        run.o.source, run.o.face_offset, asked = None, 0.0, []
        with mock.patch.object(verify_report, "run_tool", lambda *a: (asked.append(" ".join(map(str, a))), (1, "ERROR 1.0s covers 20% of the face"))[1]):
            self.assertEqual(gate("caption-look").check(run).faults, ["1.0s covers 20% of the face"])
        self.assertRegex(asked[-1], r"face_clear\.py --mode captions --only-captions .*--faces \S*a\.faces\.json --source")
        self.assertRegex(gate("caption-look").fix(run), r"hf_scaffold\.py .*--faces \S*a\.faces\.json.* && .*hf\.py render")

    def test_a_text_outside_the_zone_is_moved_and_not_retimed(self):
        run = self.run_on(hf__index_html=PAGE)
        write(Path(run.file("text.json")), {"errors": [{"check": "zone"}]})
        self.assertNotIn("--fix", gate("text").fix(run))
        write(Path(run.file("text.json")), {"errors": [{"check": "dwell"}]})
        self.assertIn("--fix", gate("text").fix(run))

    def test_burned_captions_are_fixed_where_the_build_reads_them(self):
        words = [{"text": t, "start": a, "end": b} for a, b, t in WORDS]
        run = self.run_on(hf__index_html=PAGE, beats__beats_json={"cues": []}, narration__words_json=words)
        self.assertEqual(Path(run.captions).name, "words.json")
        fix = gate("captions").fix(run)
        self.assertNotIn("fixed.srt", fix)
        steps = fix.split(" && ")
        self.assertRegex(steps[0], r"caption_sync\.py .*--fix \S*words\.json")
        self.assertRegex(steps[1], r"beats_check\.py")
        self.assertRegex(steps[2], r"hf_scaffold\.py .*--captions \S*words\.json.*--base \S*talk\.mp4")
        self.assertRegex(steps[3], r"hf\.py render")

    def test_a_newer_copy_among_the_checkouts_is_named(self):
        def copy(version):
            write(rp.DIR / "checkout" / ".claude-plugin" / "plugin.json", {"name": "editbay", "version": version})
            write(self.user, {"checkouts": [str(rp.DIR / "checkout")]})
            return self.run_on()
        self.assertEqual([], verify_report.check_version(copy("0.0.1")).faults)
        run = copy("999.0.0")
        self.assertTrue(gate("editbay-version").when(run))
        self.assertIn("999.0.0", verify_report.check_version(run).faults[0])
        self.assertIn(str(rp.DIR / "checkout"), gate("editbay-version").fix(run))


class Styles(unittest.TestCase):
    def test_a_reel_cut_like_the_style_passes_and_a_front_loaded_one_fails(self):
        style = ROOT / "skills/style-craft-reel/acceptance.json"

        def faults(*cuts, end=16.0):
            edges = [0, *cuts, end]
            frames = {"cuts": [{"t": t} for t in cuts], "shots": [{"start": a, "end": b} for a, b in zip(edges, edges[1:])]}
            return verify_report.check_style(SimpleNamespace(style=style, frames=frames)).faults
        self.assertEqual([], faults(7, 11, 11.5, 12, 12.5, 13))
        self.assertEqual(2, len(faults(1, 2, 3, 4, 15.5)))
        self.assertEqual(1, len(faults()))   # no cut at all

    def test_every_shipped_file_holds_numbers_the_gate_reads(self):
        files = list((ROOT / "skills").glob("*/acceptance.json"))
        self.assertTrue(files)
        for path in files:
            for key, (low, high) in json.loads(path.read_text(encoding="utf-8")).items():
                self.assertIn(key, verify_report.STYLE_NUMBERS, path)
                self.assertLess(low, high)


if __name__ == "__main__":
    unittest.main()
