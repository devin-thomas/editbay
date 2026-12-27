"""What hf_scaffold.py writes: a plain ground, one heading line, the safe zone, captions, the talking-head layout."""
import json, os, re, subprocess, sys, tempfile, types, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import captions, hf_scaffold as scaffold, safe_zone
from ffpin import FFMPEG


def boxes(page, pattern):
    """(left, top, right, bottom) of each element whose tag matches, from its inline style."""
    out = []
    for tag in re.findall(rf"<[^>]*{pattern}[^>]*>", page):
        px = {k: float(v) for k, v in re.findall(r"\b(left|top|width|height):(-?[\d.]+)px", tag)}
        out.append((px["left"], px["top"], px["left"] + px["width"], px["top"] + px["height"]))
    return out


class ScaffoldCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.brand = {"id": "test", "palette": {"accent": "#ff0000"}}
        os.environ["EDITBAY_CONFIG"] = str(self.dir / "none.json")
        self.addCleanup(os.environ.pop, "EDITBAY_CONFIG")

    def build(self, cues, *args, size="1920x1080", words=None, ok=True):
        out = self.dir / "hf"
        out.mkdir(exist_ok=True)
        (out / "hyperframes.json").write_text("{}", encoding="utf-8")
        said = words or [{"text": t, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, t in enumerate("this is six .1 seconds of speech".split())]
        (self.dir / "words.json").write_text(json.dumps(said), encoding="utf-8")
        (self.dir / "beats.json").write_text(json.dumps({"duration": 10, "words": "words.json", "cues": cues}), encoding="utf-8")
        (self.dir / "brand.json").write_text(json.dumps(self.brand), encoding="utf-8")
        r = subprocess.run([sys.executable, str(TOOLS / "hf_scaffold.py"), "--beats", str(self.dir / "beats.json"), "--brand",
                            str(self.dir / "brand.json"), "--out", str(out), "--size", size, *map(str, args)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return (out / "index.html").read_text(encoding="utf-8") if ok else r.stdout + r.stderr

    def cue(self, kind="side-card", zone="left", content=None, **more):
        return {"id": "C01", "kind": kind, "zone": zone, "start": 1.0, "end": 4.0, "content": content or {"title": "Name the agent"}, **more}

    def file(self, name, data=b"x"):
        (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
        (self.dir / name).write_bytes(data)
        return self.dir / name


class LookTests(ScaffoldCase):
    def test_the_default_ground_is_flat_black(self):
        page = self.build([self.cue()])
        self.assertIn("--bg: #000000;", page)
        self.assertNotIn("gradient(", page)
        self.assertNotIn("bg-glow", page)

    def test_what_the_piece_ends_on_has_no_exit(self):
        leaves = lambda page: 'tl.to("#C01", {opacity: 0' in page
        self.assertTrue(leaves(self.build([self.cue()])))
        for kind, zone in (("side-card", "left"), ("title", "top"), ("takeover", "full"), ("bullet", "top")):
            page = self.build([dict(self.cue(kind, zone), start=5.0, end=10.4)])   # the piece is 10 s
            self.assertFalse(leaves(page), kind)
            self.assertIn('id="C01" class="clip', page)
            self.assertIn(f'data-start="{scaffold.ftime(5)}" data-duration="{scaffold.ftime(5)}"', page)

    def test_every_shipped_brand_is_plain(self):
        for path in (ROOT / "brands").glob("*.json"):
            self.brand = json.loads(path.read_text(encoding="utf-8"))
            (self.brand.get("logo") or {}).pop("bug", None)
            page = self.build([self.cue()])
            self.assertNotIn("gradient(", page, path.name)
            self.assertIn("--bg: #000000;", page, path.name)
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"eyebrow|kicker|machine label")

    def test_a_brand_that_asks_for_a_glow_gets_it(self):
        self.brand["background"] = {"style": "glow", "color": "#101010"}
        page = self.build([self.cue()])
        self.assertIn('id="bg-glow"', page)
        self.assertIn("--bg: #101010;", page)
        self.assertNotIn("gradient(", self.build([self.cue()], "--background", "flat"))

    def test_labels_above_a_heading_become_part_of_it(self):
        content = {"title": "Name the agent", "subtitle": "Say who is acting"}
        for extra, line in (({"kicker": "Step one"}, "Step one: Name the agent"), ({"number": "02"}, "2. Name the agent")):
            for kind in ("side-card", "step", "lower-third", "takeover", "bullet"):
                page = self.build([self.cue(kind, content={**content, **extra, "items": ["a"]})])
                self.assertIn(line, page)
                self.assertNotRegex(page, r'class="(kicker|num)"|\.kicker|id="hud|uppercase|data-decorative')


class ZoneTests(ScaffoldCase):
    def test_every_zone_and_the_captions_stay_in_the_safe_zone(self):
        for size in ("1080x1920", "1920x1080"):
            w, h = (int(v) for v in size.split("x"))
            zone = safe_zone.load(w, h)
            for name in scaffold.ZONES:
                if name == "full":
                    continue
                page = self.build([self.cue(zone=name)], "--captions", self.dir / "words.json", size=size)
                self.assertEqual([zone.outside(b) for b in boxes(page, f"z-{name}")], [""], (size, name))
            left, width, bottom = (int(v) for v in re.search(r"\.cap-line \{ position: absolute; left: (\d+)px; width: (\d+)px; bottom: (\d+)px", page).groups())
            self.assertEqual(zone.outside((left, h - bottom - 100, left + width, h - bottom)), "", size)

    def test_the_brand_mark_sits_in_its_corner_inside_the_zone(self):
        self.brand["logo"] = {"bug": {"file": "mark.svg", "corner": "bottom-right", "size_px": 60}}
        self.file("mark.svg", b"<svg/>")
        page = self.build([self.cue()], size="1080x1920")
        box = boxes(page, 'id="bug"')[0]
        self.assertEqual(safe_zone.load(1080, 1920).outside(box), "")
        self.assertEqual(box, (740, 1188, 800, 1248))


class CaptionTests(ScaffoldCase):
    def test_burned_captions_are_the_subtitle_lines(self):
        page = self.build([], "--captions", self.dir / "words.json")
        burned = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r'<div id="cap\d+"[^>]*>(.*?)</div>', page)]
        self.assertEqual(burned, [c["text"] for c in captions.group(captions.load_words(str(self.dir / "words.json")))])
        self.assertIn("6.1", " ".join(burned))

    def test_right_to_left_captions_carry_their_direction(self):
        said = [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate("مرحبا بكم في القناة".split())]
        self.assertRegex(self.build([], "--captions", self.dir / "words.json", words=said), r'id="cap0"[^>]*dir="rtl"')
        self.assertRegex(self.build([], "--captions", self.dir / "words.json"), r'id="cap0"[^>]*dir="ltr"')

    def test_notation_is_drawn_from_files_that_exist(self):
        self.file("opts.json", json.dumps({"icons": {"six .1": ["n/a.svg"]}}).encode())
        said = [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate("press three h now".split())]
        self.file("opts.json", json.dumps({"icons": {"3 h": ["n/3.svg", "n/h.svg"]}}).encode())
        args = ("--captions", self.dir / "words.json", "--caption-options", self.dir / "opts.json")
        self.assertIn("n/3.svg, n/h.svg", self.build([], *args, words=said, ok=False))
        self.file("n/3.svg"), self.file("n/h.svg")
        page = self.build([], *args, words=said)
        self.assertIn('<img src="assets/notation/3.svg" alt="3 h" /><img src="assets/notation/h.svg" alt="3 h" />', page)

    def test_numbers_in_captions_are_the_projects_choice(self):
        said = [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate("you need three tools now".split())]
        args = ("--captions", self.dir / "words.json")
        cue = [self.cue("word-highlight", "bottom")]
        self.assertIn('<span class="tx">3</span>', self.build(cue, *args, words=said))
        page = self.build(cue, *args, "--numbers", "spoken", words=said)
        self.assertEqual(page.count('<span class="tx">three</span>'), 2)   # the caption and the highlighted words
        self.assertNotIn('<span class="tx">3</span>', page)
        self.assertEqual(json.loads((self.dir / "captions.json").read_text(encoding="utf-8")), {"numbers": "spoken"})
        self.assertIn('<span class="tx">three</span>', self.build([], *args, "--caption-options", self.dir / "captions.json", words=said))

    def test_a_caption_fix_that_matches_nothing_stops_the_scaffold(self):
        self.file("opts.json", json.dumps({"fixes": {"nine moons": "nine Moons"}}).encode())
        out = self.build([], "--captions", self.dir / "words.json", "--caption-options", self.dir / "opts.json", ok=False)
        self.assertIn('"nine moons"', out)


class OverlayTests(ScaffoldCase):
    def test_a_track_credit_shrinks_on_its_word(self):
        page = self.build([self.cue("now-playing", "bottom", {"title": "Song", "artist": "Someone", "tuck_at": 2.5})])
        self.assertRegex(page, r'tl\.to\("#C01 \.now", \{scale: 0\.62[^}]*\}, 2\.5\)')

    def test_a_lift_crops_and_enlarges_the_footage_in_sync(self):
        self.file("talk.mp4")
        page = self.build([self.cue("lift", "center", {"crop": [0.5, 0.0, 1.0, 0.25], "width": 0.5})], "--base", self.dir / "talk.mp4")
        self.assertRegex(page, r'id="C01" class="lift" style="width:960px;height:270px;"')
        self.assertRegex(page, r'<video id="C01-video" src="assets/talk\.mp4"[^>]*data-media-start="1"[^>]*style="width:1920px;left:-960px;top:-0px;"')

    def test_a_punch_in_scales_the_footage_and_draws_nothing(self):
        self.file("talk.mp4")
        jump = {"id": "J1", "kind": "punch-in", "start": 1.0, "end": 2.0, "scale": 1.12, "hides": [1.0]}
        page = self.build([jump], "--base", self.dir / "talk.mp4")
        self.assertNotIn('id="J1"', page)
        self.assertRegex(page, r'<div id="base-frame"><video id="base"')
        self.assertIn('tl.set("#base-frame", {scale: 1.12}, 1.0);', page)
        self.assertIn('tl.set("#base-frame", {scale: 1}, 2.0);', page)
        self.assertIn("J1 is a punch-in: add --base", self.build([jump], ok=False))
        self.assertNotIn("base-frame\"", self.build([], "--base", self.dir / "talk.mp4"))

    def test_a_cover_fills_the_frame_from_its_first_frame(self):
        self.file("broll.mp4"), self.file("still.png")
        for src, tag in (("broll.mp4", "video"), ("still.png", "img")):
            page = self.build([{"id": "J1", "kind": "cover", "zone": "full", "start": 1.0, "end": 3.0, "content": {"src": src}}])
            self.assertRegex(page, rf'id="J1" class="(clip )?cover"[^>]*><{tag} ')
            self.assertNotIn('"#J1"', page)   # no fade: the jump would show through it

    def test_a_looping_clip_fills_its_slot(self):
        self.file("c.mp4")
        page = self.build([self.cue("image-panel", content={"src": "c.mp4", "clip_seconds": 1.25}, fill="loop")])
        self.assertEqual(re.findall(r'<video[^>]*data-start="([\d.]+)" data-duration="([\d.]+)"', page), [("1", "1.25"), ("2.25", "1.25"), ("3.5", "0.5")])

    def test_a_video_in_a_card_is_the_only_timed_element_and_has_an_id(self):
        self.file("c.mp4")
        page = self.build([self.cue("image-panel", content={"src": "c.mp4"})])
        self.assertRegex(page, r'<div id="C01" class="card panel" style="[^"]*"><video id="C01-video"[^>]*data-start="1"')
        self.assertRegex(page, r'tl\.to\("#C01", \{opacity: 0')

    def test_the_talking_head_layout_stacks_screen_captions_and_cutout(self):
        screen = self.dir / "screen.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=blue:s=320x240:r=30:d=0.2", str(screen)], check=True)
        self.file("me.webm")
        page = self.build([], "--screen", screen, "--cutout", self.dir / "me.webm", "--captions", self.dir / "words.json", size="1080x1920")
        self.assertEqual(boxes(page, 'id="screen-card"'), [(28, 150, 1052, 918)])
        self.assertLess(page.index('id="cutout"'), page.index('id="cap0"'))
        bottom = int(re.search(r"\.cap-line \{[^}]*bottom: (\d+)px", page).group(1))
        self.assertTrue(918 < 1920 - bottom <= 1100)

    def test_a_presenter_is_matted_once_per_source(self):
        source, runs = self.file("talk.mp4", b"footage"), []

        def run(cmd):
            runs.append(cmd)
            Path(cmd[-1]).write_bytes(b"matte")
            return types.SimpleNamespace(returncode=0)
        first = scaffold.matte_for(str(source), str(self.dir / "mattes"), run)
        self.assertEqual(scaffold.matte_for(str(source), str(self.dir / "mattes"), run), first)
        self.assertEqual(len(runs), 1)
        source.write_bytes(b"new footage")
        self.assertNotEqual(scaffold.matte_for(str(source), str(self.dir / "mattes"), run), first)


if __name__ == "__main__":
    unittest.main()
