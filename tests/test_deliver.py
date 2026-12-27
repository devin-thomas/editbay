import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from media_delivery import clip, ffmpeg, run, seed_report, size_of


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Delivery(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.renders = self.dir / "renders"
        self.renders.mkdir()
        self.out = self.dir / "deliver"
        # A config with no size or fps in the profile, so these cases measure packaging alone.
        self.config = self.dir / "editbay.json"
        self.config.write_text(json.dumps({"delivery_profiles": {
            "youtube": {"target_lufs": -14, "true_peak": -1.0}, "shorts": {"target_lufs": -14, "true_peak": -1.0}}}),
            encoding="utf-8")

    def deliver(self, *args):
        files = [a.split("=", 1)[1] for a in map(str, args) if "=" in a and a.endswith(".mp4")]
        files = [f for f in files if os.path.isfile(f)]
        seed_report(self.dir, *files)
        return run("deliver.py", "--out", self.out, "--slug", "demo", "--config", self.config, *args)

    def manifest(self):
        return json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))

    def test_vertical_thumbnail_keeps_its_aspect(self):
        src = clip(self.renders / "v.mp4", size="360x640", volume_db=7)
        r = self.deliver("--file", f"vertical={src}", "--thumb-from", src, "--thumb-at", "0.5")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(size_of(self.out / "demo-thumb-A.jpg"), (720, 1280))

    def test_a_master_behind_a_symlink_is_left_untouched(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        backup = self.dir / "backup.mp4"
        backup.write_bytes(b"the backed-up master")
        self.out.mkdir()
        try:
            os.symlink(backup, self.out / "demo-master.mp4")
        except OSError:
            self.skipTest("this account cannot create symlinks")
        r = self.deliver("--file", f"master={src}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(backup.read_bytes(), b"the backed-up master")
        self.assertFalse((self.out / "demo-master.mp4").is_symlink())
        self.assertEqual(sha(self.out / "demo-master.mp4"), sha(src))

    def test_a_master_behind_a_hard_link_is_left_untouched(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        backup = self.dir / "backup.mp4"
        backup.write_bytes(b"the backed-up master")
        self.out.mkdir()
        os.link(backup, self.out / "demo-master.mp4")
        r = self.deliver("--file", f"master={src}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(backup.read_bytes(), b"the backed-up master")
        self.assertEqual(sha(self.out / "demo-master.mp4"), sha(src))

    def test_an_earlier_delivered_master_is_kept_beside_the_new_one(self):
        first = clip(self.renders / "a.mp4", volume_db=7)
        second = clip(self.renders / "b.mp4", volume_db=7, seconds=3)
        self.assertEqual(self.deliver("--file", f"master={first}").returncode, 0)
        r = self.deliver("--file", f"master={second}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sha(self.out / "demo-master.prev1.mp4"), sha(first))
        self.assertEqual(sha(self.out / "demo-master.mp4"), sha(second))

    def test_a_source_already_in_the_delivery_folder_is_accepted(self):
        self.out.mkdir()
        src = clip(self.out / "demo-master.mp4", volume_db=7)
        r = self.deliver("--file", f"master={src}", "--asset", f"cover={src}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_delivery_opens_with_the_master_to_watch_and_labels_previews(self):
        review = clip(self.renders / "r.mp4", volume_db=7)
        master = clip(self.renders / "m.mp4", volume_db=7, seconds=3)
        r = self.deliver("--file", f"review={review}", "--file", f"master={master}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.out / "DELIVERY.md").read_text(encoding="utf-8")
        target = str((self.out / "demo-master.mp4").resolve())
        head = text.split("## ")[0]
        self.assertIn(f"Watch this: {target}", head)
        opener = "ii" if os.name == "nt" else "open" if os.uname().sysname == "Darwin" else "xdg-open"
        self.assertIn(f'{opener} "{target}"', head)
        self.assertIn("review (preview, not the master)", text)
        self.assertIn(str((self.out / "demo-review.mp4").resolve()), text)

if __name__ == "__main__":
    unittest.main()
