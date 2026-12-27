"""cutout.py: images shared between machines, with the machines replaced by a function, and one real pass of the host's part.

Run from the editbay root: python -m unittest tests.test_cutout -v"""
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import cutout  # noqa: E402


class Sharing(unittest.TestCase):
    def share(self, images, broken=()):
        done = []

        def cut(host, image):
            if host in broken:
                raise RuntimeError("offline")
            done.append(image)
            return image

        said = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
            left = cutout.share_out(images, ["one", "two", "three"], cut)
        return sorted(done), sorted(left), said.getvalue()

    def test_every_image_is_cut_once(self):
        self.assertEqual(self.share(list("abcde")), (list("abcde"), [], ""))

    def test_a_failed_machines_image_goes_to_another(self):
        done, left, said = self.share(list("abcde"), broken=("one", "three"))
        self.assertEqual((done, left), (list("abcde"), []))
        self.assertIn("one dropped: offline", said)

    def test_images_nobody_could_cut_are_returned(self):
        self.assertEqual(self.share(list("ab"), broken=("one", "two", "three"))[:2], ([], ["a", "b"]))


@unittest.skipUnless(os.name == "posix", "the stand-in npx is a shell script")
class OnAHost(unittest.TestCase):
    """The program a host runs, with ssh replaced by a local shell and npx by a script that answers with a PNG."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "bin").mkdir()
        self.photo = self.dir / "face.JPG"
        self.photo.write_bytes(b"photo")
        self.script("ssh", 'for last; do :; done; exec sh -c "$last"')
        before = os.environ["PATH"]
        os.environ["PATH"] = f"{self.dir / 'bin'}{os.pathsep}{before}"
        os.environ["GEMINI_API_KEY"] = "paid"
        self.addCleanup(os.environ.pop, "GEMINI_API_KEY")
        self.addCleanup(os.environ.update, PATH=before)
        self.entry = {"ssh": "studio", "python": sys.executable, "work_root": str(self.dir / "work"), "path": [str(self.dir / "bin")], "nice": 0}

    def script(self, name, body):
        path = self.dir / "bin" / name
        path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def test_the_cut_out_comes_back_and_nothing_stays_there(self):
        self.script("npx", 'echo "loading the model"; echo "$@ key=$GEMINI_API_KEY" > ' + str(self.dir / "said")
                    + '; for last; do :; done; printf "\\211PNG" > "$last"; cat "$4" >> "$last"')
        target = self.dir / "face-cut.png"
        cutout.cut_there(self.entry, self.photo, target, 60)
        self.assertEqual(target.read_bytes(), b"\x89PNGphoto")
        said = (self.dir / "said").read_text(encoding="utf-8")
        self.assertRegex(said, r"--yes hyperframes@[\d.]+ remove-background \S+in\.jpg -o \S+out\.png key=\n")
        self.assertEqual(list((self.dir / "work").iterdir()), [])

    def test_a_host_that_fails_says_why_and_nothing_stays_there(self):
        self.script("npx", "echo 'no space left' >&2; exit 3")
        with self.assertRaisesRegex(RuntimeError, "exit 3: no space left"):
            cutout.cut_there(self.entry, self.photo, self.dir / "x.png", 60)
        self.assertEqual(list((self.dir / "work").iterdir()), [])

    def test_the_command_uses_the_hosts_in_the_config(self):
        self.script("npx", 'for last; do :; done; printf "\\211PNG" > "$last"')
        config = self.dir / "config.json"
        config.write_text(json.dumps({"render_hosts": {"studio": self.entry, "local": {"tmp": "/tmp"}}}), encoding="utf-8")
        tool = [sys.executable, str(Path(cutout.__file__))]
        env = {**os.environ, "EDITBAY_CONFIG": str(config)}
        done = subprocess.run([*tool, str(self.photo), "--out", str(self.dir / "cut")], capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("(studio)", done.stdout)
        self.assertTrue((self.dir / "cut" / "face-cut.png").is_file())
        self.script("npx", "exit 1")
        done = subprocess.run([*tool, str(self.photo)], capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(done.returncode, 1)
        self.assertIn("not cut out: " + str(self.photo), done.stderr)


if __name__ == "__main__":
    unittest.main()
