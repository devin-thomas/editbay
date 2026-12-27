"""Delivery runs verify_report on anything unmeasured. These cases run the real verifier."""
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from media_delivery import ffmpeg, loudness_of, run

sys.path.insert(0, str(Path(__file__).resolve().parent / "gates"))
from media import clip  # panning shots that every picture gate passes


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class DeliveryVerifies(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def deliver(self, src, *args):
        return run("deliver.py", "--out", self.dir / "deliver", "--slug", "demo", "--file", f"master={src}", *args,
                   cwd=self.dir)

    def test_an_unmeasured_quiet_render_is_corrected_verified_and_reused(self):
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=5", "-af", "volume=-3dB", self.dir / "quiet.wav")
        src = clip(self.dir / "m.mp4", audio=self.dir / "quiet.wav")
        (self.dir / "qa").mkdir()
        (self.dir / "qa" / "LOOK.md").write_text(f"{sha(src)[:12]}\n0:00.10 a chart\n0:02.00 the same chart, turned\n0:04.00 a green chart\n", encoding="utf-8")
        r = self.deliver(src)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        delivered = self.dir / "deliver" / "demo-master.mp4"
        self.assertAlmostEqual(loudness_of(delivered), -14, delta=1.0)
        report = self.dir / "qa" / "REPORT.md"
        self.assertIn(sha(delivered), report.read_text(encoding="utf-8"))
        item = json.loads((self.dir / "deliver" / "manifest.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(item["source_sha256"], sha(src))
        self.assertIn("target -14", " ".join(s.get("what", "") for s in item["steps"]))
        stamp = report.stat().st_mtime_ns
        r = self.deliver(src)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(report.stat().st_mtime_ns, stamp, "a matching report is used as it is")

if __name__ == "__main__":
    unittest.main()
