"""Text checks (tools/text_check.py, text_dwell.py, text_page.py): the time arithmetic, then tiny pages in headless Chrome."""
import json, re, subprocess, sys, tempfile, unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import safe_zone, text_check as tc, text_dwell as td, text_page

# The part of a GSAP timeline the page needs: fromTo with opacity, x and y, seek, and tweens that can be moved.
TIMELINE = """
const tl = (() => { const list = [];
  return { fromTo(sel, a, b, at) { const els = [...document.querySelectorAll(sel)]; let start = at; const d = b.duration || 0.001;
      list.push({ targets: () => els, duration: () => d, startTime: (v) => { if (v === undefined) return start; start = v; },
        apply(t, first) { if (t < start && !first) return; const k = Math.min(1, Math.max(0, (t - start) / d)); const mix = (p, z) => (p in b ? a[p] + (b[p] - a[p]) * k : null);
          for (const e of els) { const o = mix('opacity'), x = mix('x'), y = mix('y'); if (o !== null) e.style.opacity = o;
            if (x !== null || y !== null) e.style.transform = `translate(${x || 0}px, ${y || 0}px)`; } } }); return this; },
    getChildren: () => list,
    seek(t) { const seen = new Set(); for (const w of [...list].sort((p, q) => p.startTime() - q.startTime())) { w.apply(t, !seen.has(w.targets()[0])); seen.add(w.targets()[0]); } } }; })();
"""


def page(body, script="", size=(1280, 720), duration=6, style=""):
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>* {{ margin: 0; box-sizing: border-box; }}
body {{ background: #000; }} #root {{ position: relative; width: {size[0]}px; height: {size[1]}px; overflow: hidden; color: #fff;
font: 40px sans-serif; }} .clip {{ position: absolute; }} {style}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{duration}" data-fps="60" data-width="{size[0]}" data-height="{size[1]}">{body}</div>
<script>window.__timelines = {{}};{TIMELINE}{script}
window.__timelines["main"] = tl;</script></body></html>"""


def clip(ident, text, start, length, x=100, y=300, more="", css=""):
    return f'<div id="{ident}" class="clip" data-start="{start}" data-duration="{length}" style="left:{x}px;top:{y}px;{css}" {more}>{text}</div>'


class ArithmeticTests(unittest.TestCase):
    def test_a_text_is_read_no_faster_than_it_arrives(self):
        span = lambda s, e, d: {"start": s, "end": e, "dwell": d}
        self.assertEqual(td.appearances([0, 1, 1, 0, 1], 1.0, step=0.1), [span(0.1, 0.3, 0.2), span(0.4, 0.5, 0.1)])
        typed = [k / 10 for k in range(1, 11)] + [1] * 5
        self.assertEqual(td.reading_time(typed, 1.0, 0.1), 1.5)  # the voice's own pace: nothing is lost
        self.assertEqual(td.reading_time([0.1] * 10 + [1] * 2, 2.0, 0.1), 0.4)

    def test_a_line_something_passes_over_stays_one_appearance(self):
        self.assertEqual(td.appearances([1, 1, 0, 0, 1, 1], 1.0, lit=[1] * 6, step=0.1), [{"start": 0, "end": 0.6, "dwell": 0.4}])

    def test_a_counter_is_one_line(self):
        at = lambda text, s, e: {"text": text, "start": s, "end": e, "dwell": e - s, "box": [0, 0, 100, 20]}
        joined = td.join_counters([at("0 of 6 songs", 1, 1.2), at("1 of 6 songs", 1.2, 1.4), at("other words", 1.4, 3)])
        self.assertEqual([(t["text"], t["start"], t["end"]) for t in joined], [("1 of 6 songs", 1, 1.4), ("other words", 1.4, 3)])

    def test_time_needed_grows_with_the_words(self):
        self.assertEqual(td.dwell_needed("6 of 6 match"), 1.2)
        self.assertEqual(td.dwell_needed("yes"), 1.0)
        self.assertEqual(td.dwell_needed("one two three four five six seven", caption=True), 1.0)
        self.assertEqual((td.dwell_needed("go now", flash=True), td.dwell_needed("four words are read", flash=True)), (0.2, 1.2))

    def test_a_short_line_holds_then_comes_in_early_then_moves_the_next(self):
        span = lambda s, e, need, **more: {"start": s, "end": e, "need": need, **more}
        self.assertEqual(td.plan_spans([span(2, 2.5, 1.2)], 10), [{"start": 2, "end": 3.2, "short": 0}])
        self.assertEqual(td.plan_spans([span(2, 2.5, 1.2), span(2.8, 5, 1)], 10)[0], {"start": 1.6, "end": 2.8, "short": 0})
        self.assertEqual(td.plan_spans([span(0, 2, 1), span(2, 2.5, 1.5), span(2.5, 6, 1)], 10)[1:],
                         [{"start": 2, "end": 3.5, "short": 0}, {"start": 3.5, "end": 6, "short": 0}])

    def test_what_does_not_fit_is_counted(self):
        items = [{"start": 0, "end": 1, "need": 1}, {"start": 1, "end": 1.5, "need": 1.5}, {"start": 1.5, "end": 2.5, "need": 1}]
        self.assertEqual(td.plan_spans(items, 2.5)[1], {"start": 1, "end": 1.5, "short": 1})
        self.assertEqual(td.plan_spans([{"start": 1, "end": 1.4, "need": 2, "lo": 0.5, "hi": 1.6}], 9)[0], {"start": 0.5, "end": 1.6, "short": 0.9})

    def test_a_crossing_moves_the_text_when_it_was_read_already(self):
        text = {"start": 1, "end": 5, "need": 1.5}
        self.assertEqual(td.clear_crossing(text, (3, 3.4)), ("end", 3))
        self.assertEqual(td.clear_crossing(text, (1.2, 1.6)), ("start", 1.6))
        self.assertEqual(td.clear_crossing({"start": 1, "end": 3, "need": 1.5}, (1.8, 2.2)), ("mover", 1.2))

    def test_joined_captions_keep_their_words_and_ids(self):
        doc = '<b id="cap0" data-start="0" data-duration="0.5"><p><i>Yes</i></p></b>\n<b id="cap1"><p><i id="w">it does</i></p></b>'
        self.assertEqual(td.join_captions(doc, "cap0", "cap1"),
                         '<b id="cap0" data-start="0" data-duration="0.5" style="white-space:normal"><p style="white-space:normal"><i>Yes</i> '
                         '<span id="cap1"><i id="w">it does</i></span></p></b>\n')

    def test_clip_times_are_written_on_the_frame_grid(self):
        doc = '<div class="clip" id="a" data-start="1" data-duration="0.4"><br/>x</div>'
        self.assertIn('data-start="1.016667" data-duration="1.2"', td.set_clip(doc, "a", 1.015, 2.215, 60))

    def test_brand_colours_allow_their_shades_and_greys(self):
        blue = [(47, 128, 237)]
        self.assertTrue(all(tc.in_palette(c, blue) for c in ((47, 128, 237), (24, 64, 118), (120, 120, 126))))
        self.assertFalse(tc.in_palette((255, 153, 0), blue))


class PageCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.open = text_page.browser()
        cls.chrome = cls.open.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.open.__exit__(None, None, None)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, *args, **more):
        path = self.dir / "index.html"
        path.write_text(page(*args, **more), encoding="utf-8")
        return str(path)

    def play(self, *args, fix=False, beats=None, size=(1280, 720), **more):
        return tc.play_and_fix(self.chrome, self.write(*args, size=size, **more), size, 60, fix, beats)

    def rest(self, *args, size=(1280, 720), brand=None, zone=None, sheet=None, **more):
        res = text_page.rest(self.chrome, self.write(*args, size=size, **more), size, 36)
        self.warned = res["widows"]
        found = tc.check_look(res, 36, zone) + tc.check_brand(res, brand or {}) + (tc.check_sources(res["items"], sheet, brand or {}) if sheet else [])
        return [(e["check"], e["what"]) for e in found]


class DwellTests(PageCase):
    LINE = "Six of six match now"

    def checks(self, found):
        return [f["check"] for f in found]

    def test_a_line_up_for_a_moment_fails_and_two_seconds_pass(self):
        _, found, _ = self.play(clip("a", self.LINE, 1, 0.4))
        self.assertEqual([(f["check"], f["up"], f["need"], f["to"]) for f in found], [("dwell", 0.4, 1.5, [1.0, 2.55])])
        self.assertEqual(self.play(clip("a", self.LINE, 1, 2))[1], [])

    def test_fading_and_covered_time_do_not_count(self):
        fade = 'tl.fromTo("#a", {opacity: 0}, {opacity: 1, duration: 2}, 1);'
        texts, found, _ = self.play(clip("a", self.LINE, 1, 3), fade)
        self.assertAlmostEqual(texts[0]["dwell"], 1.6, delta=0.06)
        panel = clip("p", "", 2, 3, 0, 0, css="width:1280px;height:720px;background:#111;")
        texts, found, _ = self.play(clip("a", self.LINE, 1, 4) + panel)
        self.assertAlmostEqual(texts[0]["dwell"], 1.0, delta=0.06)
        self.assertEqual(self.checks(found), ["dwell"])

    def test_a_strike_through_and_a_card_behind_leave_the_line_readable(self):
        strike = clip("s", "", 1, 3, 100, 322, css="width:380px;height:5px;background:#fff;")
        card = clip("c", "", 0, 6, 60, 260, css="width:600px;height:140px;background:#222;")
        self.assertEqual(self.play(card + clip("a", self.LINE, 1, 3) + strike)[1], [])

    def test_a_box_moving_across_a_line_is_found_with_its_time(self):
        box = clip("b", "", 0, 6, 0, 280, css="width:150px;height:90px;background:#444;")
        move = 'tl.fromTo("#b", {x: -200}, {x: 1300, duration: 1.5}, 3);'
        _, found, _ = self.play(clip("a", self.LINE, 0.5, 5) + box, move)
        self.assertEqual(self.checks(found), ["crossed"])
        self.assertEqual((found[0]["by"], found[0]["fix"]), ("#b", "end"))
        self.assertAlmostEqual(found[0]["value"], 3.15, delta=0.15)
        wipe = 'tl.fromTo("#b", {x: 1300}, {x: 0, duration: 0.6}, 3);'
        self.assertEqual(self.play(clip("a", self.LINE, 0.5, 5) + box.replace("width:150px", "width:1280px"), wipe)[1], [])
        below = move.replace("x: -200", "x: -200, y: 200").replace("x: 1300", "x: 1300, y: 200")
        self.assertEqual(self.play(clip("a", self.LINE, 0.5, 5) + box, below)[1], [])

    def test_fix_writes_times_that_pass(self):
        (self.dir / "beats.json").write_text(json.dumps({"cues": [{"id": "a", "hold": 0.8}]}), encoding="utf-8")
        script = ('tl.fromTo("#a", {opacity: 0}, {opacity: 1, duration: 0.2}, 1); tl.fromTo("#a", {opacity: 1}, {opacity: 0, duration: 0.2}, 1.6);')
        _, found, changes = self.play(clip("a", self.LINE, 1, 0.8), script, fix=True, beats=str(self.dir / "beats.json"))
        self.assertEqual(found, [], changes)
        doc = (self.dir / "index.html").read_text(encoding="utf-8")
        self.assertEqual(doc.count('id="editbay-retime"'), 1)
        self.assertGreaterEqual(float(re.search(r'id="a"[^>]*data-duration="([\d.]+)"', doc).group(1)), 1.7)
        self.assertGreaterEqual(json.loads((self.dir / "beats.json").read_text(encoding="utf-8"))["cues"][0]["hold_min"], 1.7)

    def test_fix_moves_a_box_out_of_a_line_that_needs_all_its_time(self):
        box = clip("b", "", 0, 6, 0, 280, css="width:150px;height:90px;background:#444;")
        move = 'tl.fromTo("#b", {x: -200}, {x: 1300, duration: 1.5}, 0.8);'
        _, found, changes = self.play(clip("a", self.LINE, 0.5, 1.6) + box, move, fix=True)
        self.assertEqual(found, [], changes)

    def test_fix_joins_captions_that_go_by_too_fast(self):
        caption = lambda k, text, s, d: clip(f"cap{k}", f"<span>{text}</span>", s, d, more="data-caption")
        body = caption(0, "It checked them all", 1, 1.4) + caption(1, "and", 2.4, 0.4) + caption(2, "they match", 2.8, 0.7) + caption(3, "every single time", 3.5, 2.5)
        self.assertEqual([f["check"] for f in self.play(body)[1]], ["dwell", "dwell"])
        texts, found, changes = self.play(body, fix=True)
        self.assertEqual(found, [], changes)
        self.assertEqual(" ".join(t["text"] for t in sorted(texts, key=lambda t: t["start"])), "It checked them all and they match every single time")

    def test_a_fix_that_clears_nothing_is_taken_back(self):
        body = clip("a", "far too many words for the short time this scene has to show them all", 1, 1.2) + clip("b", "next line", 2.2, 1)
        index = self.write(body, duration=3.2)
        before = Path(index).read_bytes()
        found = tc.play_and_fix(self.chrome, index, (1280, 720), 60, True, None)[1]
        self.assertEqual(self.checks(found), ["dwell"])
        self.assertEqual(Path(index).read_bytes(), before)

    def test_text_something_always_covers_says_so(self):
        cover = clip("p", "", 0, 6, 300, 280, css="width:900px;height:100px;background:#111;")
        words = "<span>half of this</span> <span>line is hidden</span>"
        _, found, _ = self.play(clip("a", words, 0, 6, css="white-space:nowrap") + cover)
        self.assertIn("of its letters are ever clear", td.describe(found[0]))

    def test_a_mounted_composition_is_timed_too(self):
        part = '<template><style>.row { position: absolute; left: 100px; top: 100px; }</style><div id="logos-root" data-composition-id="logos"><div id="lg0" class="clip row" data-start="1" data-duration="0.4">Example Tool Name</div></div></template>'
        (self.dir / "logos.html").write_text(part, encoding="utf-8")
        host = '<div id="logos" data-composition-id="logos" data-composition-src="logos.html" data-start="2" data-duration="3"></div>'
        texts, found, _ = self.play(host)
        self.assertEqual([(f["path"], f["at"]) for f in found], [("#lg0", [3.0, 3.4])])

    def test_the_command_prints_the_times_and_fails(self):
        index = self.write(clip("a", self.LINE, 1, 0.4))
        r = subprocess.run([sys.executable, str(TOOLS / "text_check.py"), index, "--dwell", "--json", str(self.dir / "t.json")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("up 0.40 s, needs 1.5 s (1.00-1.40s): set 1.00-2.55s", r.stdout)
        self.assertEqual(json.loads((self.dir / "t.json").read_text(encoding="utf-8"))["dwell"][0]["text"], self.LINE)


class RestingPageTests(PageCase):
    def test_small_text_fails(self):
        self.assertEqual(self.rest(clip("a", "tiny", 0, 6, css="font-size:20px;")), [("size", "20px")])

    def test_a_label_above_a_heading_fails_and_a_subtitle_below_passes(self):
        card = lambda inner: clip("a", inner, 0, 6)
        label = '<div style="{}">{}</div><div style="font-size:72px">Name the agent</div>'
        for css, text in (("text-transform:uppercase", "Step one"), ("letter-spacing:.1em", "From idea"), ("font-family:monospace", "build"), ("", "01")):
            self.assertEqual([c for c, _ in self.rest(card(label.format(css, text)))], ["label"], text)
        self.assertEqual(self.rest(card('<div style="font-size:72px">Name the agent</div><div>Say who acts</div>')), [])

    def test_a_colour_or_font_outside_the_brand_fails(self):
        mono = {"palette": {"background": "#000000", "text": "#ffffff"}, "fonts": {"body": {"family": "sans-serif"}}}
        self.assertEqual(self.rest(clip("a", "plain", 0, 6), brand=mono), [])
        self.assertEqual(self.rest(clip("a", "warm", 0, 6, css="color:#ff9900"), brand=mono), [("brand", "text colour #ff9900 is not the brand's")])
        self.assertEqual(self.rest(clip("a", "warm", 0, 6, css="color:#ff9900"), brand={"palette": {"text": "#ffffff", "effects": ["#ff9900"]}}), [])
        self.assertIn("font papyrus", self.rest(clip("a", "odd", 0, 6, css="font-family:Papyrus"), brand=mono)[0][1])

    def test_a_name_the_creator_does_not_use_fails(self):
        brand = {"creator": {"on_screen_name": "Stage Name", "never_use_names": ["Legal"]}}
        self.assertEqual(self.rest(clip("a", "by Legal", 0, 6), brand=brand), [("name", 'shows "Legal"; use "Stage Name"')])

    def test_the_command_measures_the_projects_own_zone(self):
        with tempfile.TemporaryDirectory() as folder:
            hf = Path(folder) / "hf"
            hf.mkdir()
            (hf / "index.html").write_text(page(clip("a", "a line", 0, 6, y=150)), encoding="utf-8")
            (Path(folder) / "user.json").write_text('{"video_generation": "api"}', encoding="utf-8")
            wide = {"width": 1280, "height": 720}
            (Path(folder) / "editbay.json").write_text(json.dumps({"delivery_profiles": {"open": wide, "strict": {**wide, "safe_zone": {"top": 0.4}}}}), encoding="utf-8")
            for profile, code in (("open", 0), ("strict", 1)):
                r = subprocess.run([sys.executable, str(TOOLS / "text_check.py"), str(hf), "--profile", profile, "--config", str(Path(folder) / "user.json")],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual(r.returncode, code, r.stdout + r.stderr)

    def test_text_under_the_button_rail_fails(self):
        size = (1080, 1920)
        zone = safe_zone.Zone("shorts", (120, 288, 888, 1248), (800, 840, 888, 1248))
        text = lambda y: clip("a", "a caption that runs wide", 0, 6, 420, y, css="white-space:nowrap;font-family:monospace;font-size:32px")
        self.assertIn("button rail", dict(self.rest(text(900), size=size, zone=zone))["zone"])
        self.assertNotIn("zone", dict(self.rest(text(500), size=size, zone=zone)))

    def test_right_to_left_text_needs_its_direction_and_whole_words(self):
        self.assertIn("dir=", self.rest(clip("a", "مرحبا بكم", 0, 6))[0][1])
        self.assertEqual(self.rest(clip("a", "مرحبا بكم", 0, 6, more='dir="rtl"')), [])
        letters = "".join(f'<span style="display:inline-block">{c}</span>' for c in "مرحبا")
        self.assertIn(("script", "joined letters are in separate boxes; animate whole words"), self.rest(clip("a", letters, 0, 6, more='dir="rtl"')))

    def test_a_character_no_font_draws_fails(self):
        self.assertIn("no font draws", self.rest(clip("a", "ok \U0010FFFC", 0, 6))[0][1])

    def test_numbers_in_custom_scenes_are_checked_against_the_cue(self):
        sheet = {"cues": [{"id": "a", "kind": "custom", "source": {"says": "up to 8x faster", "from": "notes"}}]}
        self.assertEqual(self.rest(clip("a", "up to 8x faster", 0, 6), sheet=sheet), [])
        self.assertEqual(self.rest(clip("a", "80x faster", 0, 6), sheet=sheet), [("source", '"80x": no source says it')])


if __name__ == "__main__":
    unittest.main()
