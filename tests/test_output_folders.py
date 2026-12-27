"""A tool that is told to write into a folder that is not there makes it (tools/output_path.py)."""
from pathlib import Path
import re
import tempfile
import unittest

from media_delivery import ROOT, clip, run


class OutputFolders(unittest.TestCase):
    def test_the_report_lands_in_a_folder_nobody_made(self):
        with tempfile.TemporaryDirectory() as folder:
            video = clip(Path(folder) / "a.mp4", seconds=2, volume_db=7)
            for tool, args in (("loudness.py", ["--json", "{}.json"]), ("av_qa.py", ["--json", "{}.json", "--md", "{}.md"]),
                               ("scene_cuts.py", ["--json", "{}.json"]), ("frame_metrics.py", ["--json", "{}.json", "--csv", "{}.csv"]),
                               ("media_probe.py", ["--json", "{}.json", "--md", "{}.md"]), ("faces.py", ["--json", "{}.json"]),
                               ("jitter.py", ["--json", "{}.json"]), ("palette.py", ["--json", "{}.json", "--swatch", "{}.png"]),
                               ("beat_grid.py", ["--json", "{}.json"])):
                stem = Path(folder) / tool[:-3] / "qa" / "report"
                named = [a.format(stem) for a in args]
                r = run(tool, *(["grid", "--bpm", 120, "--duration", 2] if tool == "beat_grid.py" else [video]), *named)
                self.assertNotIn("Traceback", r.stderr, tool)
                for path in named[1::2]:
                    self.assertTrue(Path(path).is_file(), f"{tool} did not write {path}: {r.stdout}{r.stderr}")

    def test_validate_refuses_an_output_option_that_does_not(self):
        source = (ROOT / "scripts" / "validate.py").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "scripts").mkdir()
            (Path(folder) / "tools").mkdir()
            (Path(folder) / "scripts" / "validate.py").write_text(source, encoding="utf-8")
            (Path(folder) / "tools" / "x.py").write_text('ap.add_argument("--json")\nap.add_argument("--out", type=output_path)\n', encoding="utf-8")
            import subprocess, sys
            r = subprocess.run([sys.executable, str(Path(folder) / "scripts" / "validate.py")], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(["1: --json"], re.findall(r"x\.py:(\d+: --\w+) writes a file", r.stderr), r.stderr)


if __name__ == "__main__":
    unittest.main()
