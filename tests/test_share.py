import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from media_delivery import clip, run

STUB = '''
import json, shutil, sys
from pathlib import Path
home = Path(__file__).parent
args = sys.argv[1:]
if args[:2] == ["status", "--json"]:
    print(json.dumps({"Peer": {"a": {"HostName": "my-phone", "DNSName": "my-phone.net.", "Online": True},
                               "b": {"HostName": "old-phone", "DNSName": "old-phone.net.", "Online": False}}}))
elif args[:2] == ["file", "cp"]:
    (home / "inbox").mkdir(exist_ok=True)
    shutil.copy(args[2], home / "inbox")
'''


class Share(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.big = clip(self.dir / "master.mp4", size="640x360", seconds=4)
        self.small = clip(self.dir / "review.mp4", size="160x90", seconds=1)

    def config(self, destinations, **delivery):
        path = self.dir / "editbay.json"
        path.write_text(json.dumps({"delivery": {"destinations": destinations, **delivery}}), encoding="utf-8")
        return path

    def share(self, *args):
        return run("share.py", *args, cwd=self.dir)

    def test_a_copy_fits_under_its_cap_and_the_master_keeps_its_bytes(self):
        before = self.big.read_bytes()
        cap = len(before) / 3 / 1e6
        r = self.share(self.big, "--max-mb", f"{cap:.4f}", "--out", self.dir / "out")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        made = next((self.dir / "out").glob("master.preview-*.mp4"))
        self.assertLessEqual(made.stat().st_size, int(float(f"{cap:.4f}") * 1e6))
        self.assertIn("preview, not the master", r.stdout)
        self.assertEqual(self.big.read_bytes(), before)

    def test_files_arrive_smallest_first_in_one_numbered_folder(self):
        far = self.dir / "far"
        far.mkdir()
        (far / "07_earlier.mp4").write_bytes(b"x")
        cfg = self.config({"desk": {"type": "folder", "path": str(far), "number": True}})
        r = self.share(self.big, self.small, "--config", cfg)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(p.name for p in far.iterdir()), ["07_earlier.mp4", "08_review.mp4", "09_master.mp4"])
        self.assertLess(r.stdout.index("08_review.mp4"), r.stdout.index("09_master.mp4"))
        r = self.share(self.big, self.small, "--config", cfg)
        self.assertEqual(sorted(p.name for p in far.iterdir()), ["07_earlier.mp4", "08_review.mp4", "09_master.mp4"])

    def test_masters_go_only_where_the_destination_takes_them(self):
        deliver = self.dir
        (deliver / "manifest.json").write_text(json.dumps([
            {"variant": "master", "file": "master.mp4"}, {"variant": "review", "file": "review.mp4"}]), encoding="utf-8")
        cfg = self.config({"phone": {"type": "folder", "path": str(self.dir / "phone"), "variants": ["review"]},
                           "archive": {"type": "folder", "path": str(self.dir / "archive"), "variants": ["master"]}},
                          notify=[sys.executable, "-c", "import sys; open('told.txt', 'w').write(sys.stdin.read())"])
        r = self.share("--manifest", deliver / "manifest.json", "--config", cfg)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([p.name for p in (self.dir / "phone").iterdir()], ["review.mp4"])
        self.assertEqual([p.name for p in (self.dir / "archive").iterdir()], ["master.mp4"])
        told = (self.dir / "told.txt").read_text(encoding="utf-8")
        self.assertIn("phone  review.mp4", told)
        self.assertIn("archive  master.mp4", told)

    def test_an_unreachable_destination_exits_1_and_the_others_still_get_the_file(self):
        stub = self.dir / "tailscale_stub.py"
        stub.write_text(STUB, encoding="utf-8")
        blocker = self.dir / "not-a-folder"
        blocker.write_text("x", encoding="utf-8")
        tail = {"type": "taildrop", "bin": [sys.executable, str(stub)]}
        cfg = self.config({"phone": {**tail, "device": "my-phone"}, "old": {**tail, "device": "old-phone"},
                           "desk": {"type": "folder", "path": str(blocker / "in")}})
        r = self.share(self.small, "--config", cfg)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("accepted by my-phone", r.stdout)
        self.assertIn("FAIL old  review.mp4: device 'old-phone' is offline", r.stdout)
        self.assertIn("FAIL desk  review.mp4", r.stdout)
        self.assertTrue((self.dir / "inbox" / "review.mp4").exists())

    @unittest.skipUnless(shutil.which("rclone"), "rclone is not installed")
    def test_an_rclone_remote_is_checked_by_the_size_it_lists(self):
        cfg = self.config({"drive": {"type": "rclone", "remote": f":local:{(self.dir / 'drive').as_posix()}",
                                     "number": True}})
        r = self.share(self.small, "--config", cfg)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.dir / "drive" / "01_review.mp4").stat().st_size, self.small.stat().st_size)


if __name__ == "__main__":
    unittest.main()
