"""What hf_scaffold.py writes, as a viewer gets it: text_check.py passes every kind of cue in every zone at every delivery shape,
and captions read over a white shot and keep off the speaker."""
import json, os, re, subprocess, sys, unittest
from pathlib import Path

from test_scaffold import ROOT, TOOLS, ScaffoldCase
import hf_scaffold as scaffold, safe_zone
from ffpin import FFMPEG

PROFILES = json.loads((ROOT / "config" / "config.example.json").read_text(encoding="utf-8"))["delivery_profiles"]
SHAPES = {name: f"{p['width']}x{p['height']}" for name, p in PROFILES.items() if isinstance(p, dict)}
KINDS = {
    "title": [{"title": "Editing on your phone"}, {"title": "How three small tools keep every recording honest", "subtitle": "Cut, check and ship from anywhere"}],
    "takeover": [{"title": "Transcription without waiting", "subtitle": "A whole hour of speech in two minutes"}],
    "side-card": [{"title": "Name the agent", "subtitle": "Say who is acting before it acts"}],
    "step": [{"title": "Check the transcription", "number": "2"}],
    "lower-third": [{"title": "Alexandra Montgomery", "subtitle": "Documentary editor"}],
    "bullet": [{"title": "What it does", "items": ["Cut", "Check your work", "Ship the finished file"]}],
    "label": [{"title": "screen recording"}],
    "now-playing": [{"title": "Morning Theme", "artist": "The Example Trio"}],
    "word-highlight": [{}],
}
SAID = "If you edit video on your phone, listen up. This saves you an hour of transcription and internationalization.".split()


class PassesTextCheck(ScaffoldCase):
    def text_check(self, *args, ok=True):
        r = subprocess.run([sys.executable, str(TOOLS / "text_check.py"), str(self.dir / "hf"), "--brand", str(self.dir / "brand.json"), *map(str, args)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode == 0, ok, "\n".join(r.stdout.splitlines()[:40]) + r.stderr[-800:])
        return r.stdout

    def cues(self, zone):
        contents = [(kind, dict(c)) for kind, cs in KINDS.items() for c in cs]
        return [{"id": f"C{n:02d}", "kind": kind, "zone": zone, "start": n * 3.0, "end": n * 3.0 + 3, "content": content}
                for n, (kind, content) in enumerate(contents)]

    def test_every_kind_in_every_zone_at_every_shape(self):
        self.brand = json.loads((ROOT / "brands" / "neutral.json").read_text(encoding="utf-8"))
        said = [{"text": t, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, t in enumerate(SAID * 5)]
        for size in sorted({*SHAPES.values(), "1080x1080"}):
            for captions in ((), ("--captions", self.dir / "words.json")):
                for zone in scaffold.ZONES:
                    with self.subTest(size=size, zone=zone, captions=bool(captions)):
                        self.build(self.cues(zone), *captions, size=size, words=said)
                        self.text_check()

    def test_a_text_outside_the_zone_is_told_where_to_go(self):
        """The fix is the move, and the move works."""
        self.build([self.cue("title", "top", {"title": "Editing on your phone"})], size="1080x1920")
        page = self.dir / "hf" / "index.html"
        page.write_text(page.read_text(encoding="utf-8").replace("</style>", ".hero { position: relative; top: -60px; }</style>"), encoding="utf-8")
        out = self.text_check(ok=False)
        self.assertRegex(out, r"past the top edge .*move it \d+ px down")
        self.assertNotIn("--fix", out)
        css = re.search(r'put "([^"]+)" in', out).group(1)
        page.write_text(page.read_text(encoding="utf-8").replace("</style>", css + "</style>"), encoding="utf-8")
        self.text_check()


class CaptionPlace(ScaffoldCase):
    def footage(self, size="1080x1920", colour="white"):
        path = self.dir / "talk.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s={size}:r=10:d=1", str(path)], check=True)
        return path

    def band(self, page):
        """(left, top, right, bottom) of two rows of captions."""
        left, width, bottom = (int(v) for v in re.search(r"\.cap-line \{ position: absolute; left: (\d+)px; width: (\d+)px; bottom: (\d+)px", page).groups())
        size = int(re.search(r"\.cap-line \{[^}]*font-size: (\d+)px", page).group(1))
        height = int(re.search(r'data-height="(\d+)"', page).group(1))
        return left, height - bottom - 2.8 * size, left + width, height - bottom

    def captioned(self, keep=None, size="1080x1920", source=None, cues=(), **more):
        base = self.footage(source or size)
        args = ["--captions", self.dir / "words.json", "--base", base]
        if keep:
            args += ["--faces", self.file("talk.faces.json", json.dumps({"samples": [], "keep_clear": keep}).encode())]
        return self.build(list(cues), *args, size=size, **more)

    def test_captions_keep_off_the_face(self):
        for size, source, keep in (("1080x1920", None, [0.28, 0.427, 0.72, 0.646]), ("1080x1920", "1920x1080", [0.4, 0.5, 0.6, 0.95]),
                                   ("1920x1080", None, [0.3, 0.3, 0.6, 0.9]), ("1080x1080", None, [0.3, 0.4, 0.7, 0.97])):
            with self.subTest(size=size, source=source):
                w, h = (int(v) for v in size.split("x"))
                got = self.band(self.captioned(keep, size, source))
                face = safe_zone.covering(keep, tuple(int(v) for v in (source or size).split("x")), w, h)
                self.assertTrue(got[3] <= face[1] or got[1] >= face[3], (got, face))
                self.assertEqual(safe_zone.load(w, h).outside(got), "")

    def test_a_punch_in_grows_the_face_the_captions_avoid(self):
        jump = {"id": "J1", "kind": "punch-in", "start": 1.0, "end": 2.0, "scale": 1.3}
        keep = [0.3, 0.427, 0.7, 0.646]
        self.assertLess(self.band(self.captioned(keep, cues=[jump]))[3], self.band(self.captioned(keep))[3])

    def test_with_nobody_found_they_sit_at_the_foot_clear_of_the_middle(self):
        self.assertAlmostEqual(self.band(self.captioned())[3], safe_zone.load(1080, 1920).box[3], delta=1)
        self.assertEqual(self.band(self.captioned([0.3, 0.1, 0.7, 0.4]))[3], 1248)

    def test_a_speaker_no_detector_knows_stays_clear_of_the_captions(self):
        """A drawn speaker low in the frame, where the captions would go, and a map that says nothing about him."""
        self.take = self.dir / "drawn.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=0x1a2852:s=1080x1920:r=10:d=2", "-f", "lavfi", "-i",
                        "color=0xdca06e:s=356x356:r=10:d=2", "-filter_complex", "[1]format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
                        "a='255*lte(hypot(X-178,Y-178),178)'[h];[0][h]overlay=411:852", "-pix_fmt", "yuv420p", str(self.take)], check=True)
        self.file("empty.faces.json", b'{"samples": [], "detected_in": "0/4"}')
        for keep in ((), ("--faces", self.dir / "empty.faces.json")):
            page = self.build([], "--captions", self.dir / "words.json", "--base", self.take, *keep, size="1080x1920")
            left, top, right, foot = self.band(page)
            self.assertTrue(foot <= 852 or top >= 1208, (left, top, right, foot))

    def test_a_card_that_reaches_the_face_is_named_with_the_zones_that_do_not(self):
        args = ["--beats", self.dir / "beats.json", "--brand", self.dir / "brand.json", "--out", self.dir / "hf", "--captions", self.dir / "words.json",
                "--faces", self.dir / "talk.faces.json", "--base", self.dir / "talk.mp4"]
        said = lambda zone: (self.captioned([0.42, 0.2, 0.58, 0.6], "1920x1080", cues=[self.cue(zone=zone)]), subprocess.run(
            [sys.executable, str(TOOLS / "hf_scaffold.py"), *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout)[1]
        self.assertIn("C01: zone center reaches the speaker's face; clear of it: left, right", said("center"))
        self.assertNotIn("reaches", said("left"))

    def test_a_face_over_the_whole_zone_stops_with_a_way_out(self):
        base = self.footage()
        faces = self.file("f.json", json.dumps({"samples": [], "keep_clear": [0.0, 0.05, 1.0, 0.9]}).encode())
        out = self.build([], "--captions", self.dir / "words.json", "--base", base, "--faces", faces, size="1080x1920", ok=False)
        self.assertIn("--cutout", out)
        self.assertNotIn("Traceback", out)

    def test_words_read_on_their_backing_whatever_the_brand_and_the_shot(self):
        """The backing lets 16% of the shot through; white and black shots are the worst cases."""
        mix = lambda back, shot: "#" + "".join(f"{round(int(back[i:i + 2], 16) * 0.84 + shot * 0.16):02x}" for i in (1, 3, 5))
        for ground in ("#000000", "#ffffff", "#123456"):
            for accent in ("#0000aa", "#ff0000", "#ffff00", "#2f80ed"):
                brand = {"palette": {"accent": accent, "text": "#ffffff", "text_muted": "#777777"}, "background": {"color": ground}}
                back, resting, active = scaffold.caption_colours(brand, "#777777", accent)
                for ink in (resting, active):
                    for shot in (0, 255):
                        self.assertGreaterEqual(scaffold.contrast(ink, mix(back, shot)), 3, (ground, accent, ink, shot))


if __name__ == "__main__":
    unittest.main()
