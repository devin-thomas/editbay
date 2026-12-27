import json
import shutil
import tempfile
import unittest
from pathlib import Path

from media_delivery import ffmpeg, run


class DerivedAssets(unittest.TestCase):
    """A plate made by a command keeps that command, its inputs and versions, so cleanup is safe."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "assets").mkdir()
        (self.dir / "hf").mkdir()
        self.ledger = self.dir / "assets" / "ledger.json"
        ffmpeg("-f", "lavfi", "-i", "color=red:size=64x64", "-frames:v", "1", self.dir / "assets" / "source.png")
        from media_delivery import FFMPEG
        self.command = f'"{FFMPEG}" -nostdin -v error -y -i assets/source.png -vf negate assets/plate.png'
        ffmpeg("-i", self.dir / "assets" / "source.png", "-vf", "negate", self.dir / "assets" / "plate.png")

    def add(self, *args):
        return run("asset_ledger.py", "add", self.ledger, self.dir / "assets" / "plate.png", "--kind", "derived", *args,
                   cwd=self.dir)

    def test_a_deleted_plate_is_rebuilt_to_the_same_bytes(self):
        r = self.add("--command", self.command, "--input", "assets/source.png", "--tool-version", "blender=4.2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entry = json.loads(self.ledger.read_text(encoding="utf-8"))["assets"][0]
        self.assertEqual(entry["inputs"][0]["file"], "assets/source.png")
        self.assertIn("ffmpeg", entry["tool_versions"])
        self.assertEqual(entry["tool_versions"]["blender"], "4.2")
        before = (self.dir / "assets" / "plate.png").read_bytes()
        (self.dir / "assets" / "plate.png").unlink()
        r = run("asset_ledger.py", "rebuild", self.ledger, "plate.png", cwd=self.dir / "hf")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.dir / "assets" / "plate.png").read_bytes(), before)

    def test_check_names_a_derived_asset_that_cannot_be_rebuilt(self):
        self.ledger.write_text(json.dumps({"assets": [{"file": "plate.png", "kind": "derived", "source": "made it",
                                                       "license": "", "sha256": "0" * 64}]}), encoding="utf-8")
        r = run("asset_ledger.py", "check", self.ledger, "--composition", self.dir / "hf")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("plate.png: derived asset without the command that made it", r.stdout)
        self.assertIn("plate.png: derived asset without its inputs", r.stdout)

    def test_rebuild_reports_a_changed_input(self):
        self.assertEqual(self.add("--command", self.command, "--input", "assets/source.png").returncode, 0)
        ffmpeg("-f", "lavfi", "-i", "color=blue:size=64x64", "-frames:v", "1", self.dir / "assets" / "source.png")
        r = run("asset_ledger.py", "rebuild", self.ledger, "plate.png", cwd=self.dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("assets/source.png changed", r.stdout)


class ContentRecords(unittest.TestCase):
    """The ledger describes the bytes that are on screen, and a product shot names its script and build."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "hf" / "assets").mkdir(parents=True)
        self.clip = self.dir / "hf" / "assets" / "clip.png"
        ffmpeg("-f", "lavfi", "-i", "color=red:size=64x64", "-frames:v", "1", self.clip)
        (self.dir / "hf" / "index.html").write_text('<img src="assets/clip.png">', encoding="utf-8")
        self.ledger = self.dir / "ledger.json"

    def add(self, *args):
        r = run("asset_ledger.py", "add", self.ledger, self.clip, "--kind", "capture", "--source", "own screen",
                "--name", "clip.png", *args, cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def check(self):
        return run("asset_ledger.py", "check", self.ledger, "--composition", self.dir / "hf", cwd=self.dir)

    def test_a_clip_overwritten_after_it_was_described_fails(self):
        self.add("--shows", "a red square")
        self.assertEqual(self.check().returncode, 0, self.check().stdout)
        ffmpeg("-f", "lavfi", "-i", "color=blue:size=64x64", "-frames:v", "1", self.clip)
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("changed since it was described", r.stdout)

    def test_no_description_and_a_product_shot_without_a_build_fail(self):
        self.add()
        self.assertIn("nothing records what is visible", self.check().stdout)
        self.add("--shows", "the settings page", "--product-shot", "--script", "takes/settings.mjs")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("without its capture script and build", r.stdout)


if __name__ == "__main__":
    unittest.main()
