import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools" / "ffpin.py"


@unittest.skipIf(os.name == "nt", "the stand-in binaries are shell scripts")
class ChoosingFfmpeg(unittest.TestCase):
    def pick(self, *versions):
        """The version ffpin chooses from a PATH holding these ffmpeg builds, in this order; "cut-down " builds fail to encode."""
        with tempfile.TemporaryDirectory() as root:
            dirs = []
            for i, version in enumerate(versions):
                folder = Path(root, str(i))
                folder.mkdir()
                fails = "" if version == (version := version.removeprefix("cut-down ")) else '[ "$1" = -version ] || exit 1\n'
                for name in ("ffmpeg", "ffprobe"):
                    path = folder / name
                    path.write_text(f"#!/bin/sh\n{fails}echo '{name} version {version} Copyright'\n", encoding="utf-8")
                    path.chmod(path.stat().st_mode | stat.S_IXUSR)
                dirs.append(str(folder))
            env = {k: v for k, v in os.environ.items() if not k.startswith("EDITBAY_")}
            env.update(PATH=os.pathsep.join([*dirs, "/usr/bin", "/bin"]), EDITBAY_CONFIG=str(Path(root, "none.json")))
            out = subprocess.run([sys.executable, str(TOOL)], env=env, capture_output=True, text=True, encoding="utf-8")
            if out.returncode:
                return None, out.stderr
            return next(line.split(None, 1)[1] for line in out.stdout.splitlines() if line.startswith("version")), out.stderr

    def test_a_current_release_wins_over_an_older_one_and_a_build_from_master(self):
        self.assertEqual(self.pick("N-127043-g5a54fcf", "6.0.1", "9.1")[0], "9.1.0")

    def test_the_newest_older_release_is_used_with_a_note(self):
        version, note = self.pick("N-127043-g5a54fcf", "6.0.1", "8.1.2-full_build")
        self.assertEqual(version, "8.1.2")
        self.assertIn("9.0.0 or newer", note)

    def test_a_build_from_master_is_used_when_it_is_the_only_one(self):
        self.assertEqual(self.pick("N-127043-g5a54fcf")[0], "git master build")

    def test_a_cut_down_build_is_passed_over(self):
        self.assertEqual(self.pick("cut-down 9.1", "8.1.2")[0], "8.1.2")
        version, note = self.pick("cut-down 9.1")
        self.assertIsNone(version)
        self.assertIn("cut-down build", note)


if __name__ == "__main__":
    unittest.main()
