"""An old installed copy is noticed before a run starts (tools/version_check.py)."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = pathlib.Path(__file__).resolve().parents[1] / "tools" / "version_check.py"


class VersionCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name)

    def copy(self, path, version, skills):
        root = self.home / path
        (root / ".claude-plugin").mkdir(parents=True)
        (root / "tools").mkdir()
        shutil.copy(TOOL, root / "tools" / "version_check.py")
        for s in skills:
            (root / "skills" / s).mkdir(parents=True)
            (root / "skills" / s / "SKILL.md").write_text("x", encoding="utf-8")
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps(
            {"name": "editbay", "version": version, "repository": "https://example.invalid/editbay"}), encoding="utf-8")
        return root

    def run_in(self, root, published, checkouts=""):
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "EDITBAY_CHECKOUTS": checkouts}
        r = subprocess.run([sys.executable, str(root / "tools" / "version_check.py"), "--published", published],
                           capture_output=True, text=True, encoding="utf-8", env=env)
        return r.returncode, r.stdout + r.stderr

    def test_an_old_installed_copy_prints_the_update_command_and_the_newer_checkout(self):
        old = self.copy(".claude/plugins/cache/editbay/editbay/1.0.1", "1.0.1", ["rough-cut"])
        new = self.copy("src/editbay", "1.1.0", ["rough-cut", "film-critic"])
        code, out = self.run_in(old, "1.1.0", checkouts=str(new))
        self.assertEqual(code, 1)
        self.assertIn("claude plugin update editbay@editbay", out)
        self.assertIn(new.as_posix(), out)
        self.assertIn("film-critic", out)

    def test_a_current_copy_passes(self):
        root = self.copy(".claude/plugins/cache/editbay/editbay/1.10.0", "1.10.0", ["rough-cut"])
        code, out = self.run_in(root, "1.9.2")
        self.assertEqual(code, 0, out)

    def test_offline_still_finds_a_newer_copy_on_the_machine(self):
        old = self.copy(".claude/plugins/cache/editbay/editbay/1.0.1", "1.0.1", ["rough-cut"])
        new = self.copy(".claude/plugins/marketplaces/editbay", "1.2.0", ["rough-cut"])
        code, out = self.run_in(old, "https://127.0.0.1:9/plugin.json")
        self.assertEqual(code, 1)
        self.assertIn(new.as_posix(), out)

    def test_a_git_checkout_is_updated_with_a_pull(self):
        root = self.copy("src/editbay", "1.0.0", ["rough-cut"])
        (root / ".git").mkdir()
        code, out = self.run_in(root, "1.1.0")
        self.assertEqual(code, 1)
        self.assertIn("pull --ff-only", out)


if __name__ == "__main__":
    unittest.main()
