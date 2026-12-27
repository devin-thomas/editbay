"""A failed gate from the real verifier stops delivery."""
import shutil
import tempfile
import unittest
from pathlib import Path

import test_deliver_verify
from media_delivery import ffmpeg


class DeliveryStops(unittest.TestCase):
    setUp = test_deliver_verify.DeliveryVerifies.setUp
    deliver = test_deliver_verify.DeliveryVerifies.deliver

    def test_a_failed_gate_stops_delivery_and_says_how_to_fix_it(self):
        src = self.dir / "black.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1", "-f", "lavfi", "-i",
               "color=black:size=320x180:rate=30:duration=1", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1",
               "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3", "-filter_complex",
               "[0:v][1:v][2:v]concat=n=3[v];[3:a]volume=7dB[a]", "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
               "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", src)
        r = self.deliver(src)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("av-qa", r.stderr)
        self.assertIn("planned", r.stderr)
        self.assertFalse((self.dir / "deliver" / "manifest.json").exists())

if __name__ == "__main__":
    unittest.main()
