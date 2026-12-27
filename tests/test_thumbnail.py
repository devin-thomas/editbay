import json
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from media_delivery import TOOLS, clip, size_of


def png(path, width, height, pixel):
    """An RGBA PNG from pixel(x, y), with the standard library: the tool brings its own Pillow through uv."""
    raw = b"".join(b"\0" + bytes(c for x in range(width) for c in pixel(x, y)) for y in range(height))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


def figure(x, y):
    """A head (an ellipse) over shoulders, on transparent."""
    if ((x - 300) / 130) ** 2 + ((y - 200) / 160) ** 2 <= 1:
        return 200, 150, 120, 255
    return (30, 40, 90, 255) if 80 <= x < 520 and y >= 340 else (0, 0, 0, 0)


def run(tool, *args):
    return subprocess.run(["uv", "run", "-q", str(TOOLS / tool), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


@unittest.skipUnless(shutil.which("uv"), "uv is needed")
class Thumbnails(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        png(self.dir / "face.png", 600, 700, figure)
        png(self.dir / "opaque.png", 600, 700, lambda x, y: (90, 90, 90, 255))

    def option(self, key, **change):
        base = {"id": key, "title": f"Title {key}", "headline": ["MAKE IT", "REAL"], "portrait": "face.png",
                "portrait_face": [170, 40, 430, 360], "background": "#101624"}
        return {**base, **change}

    def render(self, *options):
        spec = self.dir / "spec.json"
        spec.write_text(json.dumps({"options": list(options)}), encoding="utf-8")
        return run("thumbnail.py", "render", spec, "--out", self.dir / "out")

    def failed(self, key):
        checks = json.loads((self.dir / "out" / f"{key}.checks.json").read_text(encoding="utf-8"))
        return sorted(name for name, check in checks.items() if not check["pass"])

    def test_a_hole_and_a_straight_cut_side_are_pointed_at_and_a_whole_figure_is_clean(self):
        dropped = lambda x, y: (0, 0, 0, 0) if ((x - 300) / 60) ** 2 + ((y - 460) / 60) ** 2 <= 1 else figure(x, y)
        png(self.dir / "holed.png", 600, 700, dropped)
        png(self.dir / "cropped.png", 400, 700, lambda x, y: figure(x + 200, y))
        r = self.render(self.option("whole"), self.option("holed", portrait="holed.png"),
                        self.option("cropped", portrait="cropped.png", portrait_face=[0, 40, 230, 360]))
        said = {key: [l for l in r.stdout.splitlines() if "LOOK" in l and f"{key}.png" in l] for key in ("face", "holed", "cropped")}
        self.assertEqual(said["face"], [], r.stdout)
        self.assertRegex(said["holed"][0], r"a hole in the cut-out near \(9[56]\d, [56]\d\d\)")
        self.assertIn("the left side is cut straight at x=", said["cropped"][0])
        self.assertEqual((len(said["holed"]), len(said["cropped"])), (1, 1))

    def test_three_titled_options_render_at_upload_size(self):
        r = self.render(self.option("a"), self.option("b", portrait_side="left"),
                        self.option("c", object={"text": "SKILL.md", "lines": ["one rule"]}))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for key in "abc":
            self.assertEqual(size_of(self.dir / "out" / f"{key}.jpg"), (1280, 720))
            self.assertLess((self.dir / "out" / f"{key}.jpg").stat().st_size, 2_000_000)
        listed = json.loads((self.dir / "out" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([m["title"] for m in listed], ["Title a", "Title b", "Title c"])
        self.assertTrue((self.dir / "out" / "sheet.jpg").exists())

    def test_planted_word_and_placement_faults_are_each_named(self):
        r = self.render(
            self.option("five", headline=["ONE TWO", "THREE FOUR FIVE"]),
            self.option("badge", headline_left=900, headline_top=580, headline_size=150),
            self.option("face", headline_left=800, headline_top=150, headline_size=150),
            self.option("pale", background="#f4f4f4"),
            self.option("tiny", headline=["EXTRAORDINARILY", "COUNTERPRODUCTIVE"]))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("headline_words", self.failed("five"))
        self.assertIn("duration_badge_clear", self.failed("badge"))
        self.assertIn("headline_clear_of_face", self.failed("face"))
        self.assertIn("headline_contrast", self.failed("pale"))
        self.assertIn("headline_cap_height", self.failed("tiny"))

    def test_planted_portrait_faults_are_named(self):
        r = self.render(self.option("boxed", portrait="opaque.png"), self.option("small", face_height=0.2),
                        self.option("low_res", portrait_face=[170, 40, 270, 160]))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("portrait_cut_out", self.failed("boxed"))
        self.assertIn("portrait_face_size", self.failed("small"))
        self.assertIn("portrait_source_pixels", self.failed("low_res"))

    def test_a_set_needs_three_options_each_with_its_own_title(self):
        r = self.render(self.option("a"), self.option("b", title=""))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("2 options; make at least 3", r.stdout)
        self.assertIn("b: no title", r.stdout)

    def test_a_delivery_manifest_in_the_output_folder_is_kept(self):
        (self.dir / "out").mkdir()
        (self.dir / "out" / "manifest.json").write_text('[{"variant": "master", "sha256": "x"}]', encoding="utf-8")
        r = self.render(*(self.option(k) for k in "abc"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("delivery manifest", r.stderr)
        self.assertIn("sha256", (self.dir / "out" / "manifest.json").read_text(encoding="utf-8"))

    def test_brand_reference_photos_get_a_side_by_side_likeness_sheet(self):
        brand = self.dir / "brand.json"
        brand.write_text(json.dumps({"palette": {"accent": "#ff8800"}, "thumbnail": {"portraits": ["opaque.png"]}}),
                         encoding="utf-8")
        spec = self.dir / "spec.json"
        spec.write_text(json.dumps({"brand": "brand.json", "options": [self.option(k) for k in "abc"]}), encoding="utf-8")
        r = run("thumbnail.py", "render", spec, "--out", self.dir / "out")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.dir / "out" / "a.likeness.jpg").exists())
        self.assertIn("a.likeness.jpg", r.stdout)

    def test_a_lineup_with_overlapping_faces_fails(self):
        people = [{"image": "face.png", "head": [170, 40, 430, 360], "head_height": 300, "center": x, "top": 80,
                   "glow": "#44aaff", "z": i} for i, x in enumerate((500, 560))]
        lineup = {"id": "l", "title": "Lineup", "layout": "lineup", "headline": ["BEST"], "people": people,
                  "background": "#050507"}
        r = self.render(lineup, self.option("a"), self.option("b"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("faces_apart", self.failed("l"))

    def test_frames_are_picked_from_the_cut_and_grabbed_at_the_brand_crop(self):
        video = clip(self.dir / "take.mp4", size="320x180", seconds=2)
        edl = self.dir / "edl.json"
        edl.write_text(json.dumps({"keep": [{"in": 0.0, "out": 1.0}]}), encoding="utf-8")
        r = run("thumbnail.py", "frames", video, "--cuts", edl, "--every", "0.5", "--out", self.dir / "frames")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(list((self.dir / "frames").glob("0*.jpg"))), 2)
        self.assertTrue((self.dir / "frames" / "sheet-1.jpg").exists())
        brand = self.dir / "brand.json"
        brand.write_text(json.dumps({"thumbnail": {"crop": "160:120:10:20"}}), encoding="utf-8")
        r = run("thumbnail.py", "frames", video, "--grab", "0.5", "--brand", brand, "--out", self.dir / "one.png")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(size_of(self.dir / "one.png"), (160, 120))


if __name__ == "__main__":
    unittest.main()
