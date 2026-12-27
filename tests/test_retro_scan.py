import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from media_delivery import TOOLS, run

SNAP = '''"""Snap each cut edge into the silence between words."""
def select_in(start, silences):
    return max((end for begin, end in silences if end <= start), default=start)

def snap_to_silence(keep, silences):
    return [(select_in(start, silences), end) for start, end in keep]
'''


def git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                          env=env, check=True).stdout


class RetroScan(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.editbay = self.dir / "editbay"
        (self.editbay / "tools").mkdir(parents=True)
        (self.editbay / "tools" / "cut_plan.py").write_text(
            "def select_in(time, silences):\n    return time\n\ndef snap_to_silence(keep, silences):\n    return keep\n",
            encoding="utf-8")
        (self.editbay / "tools" / "palette.py").write_text("def colours(image):\n    return []\n", encoding="utf-8")
        (self.editbay / "tools" / "same.py").write_text("print('same')\n", encoding="utf-8")
        git(self.editbay, "init", "-q", "-b", "main")
        git(self.editbay, "add", ".")
        git(self.editbay, "commit", "-qm", "base")
        self.project = self.dir / "project"
        (self.project / "work").mkdir(parents=True)
        (self.project / "work" / "snap.py").write_text(SNAP, encoding="utf-8")
        (self.project / "work" / "same.py").write_text("print('same')\n", encoding="utf-8")

    def scan(self, *args):
        return run("retro_scan.py", self.project, "--editbay", self.editbay, *args)

    def retro(self, applied):
        (self.project / "RETRO.md").write_text(
            "# Retro\n\n| # | kind | evidence | lesson | owner | change | applied |\n|---|---|---|---|---|---|---|\n"
            f"| 1 | repeat | said twice | hold the card | beat-sheet | rule added | {applied} |\n"
            "| 2 | repeat | brief | only this video's colour | project only | brief | |\n", encoding="utf-8")

    def test_a_script_editbay_lacks_is_listed_with_the_closest_tool(self):
        r = self.scan()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("work/snap.py  6 lines, closest tools/cut_plan.py", r.stdout)
        self.assertNotIn("same.py", r.stdout)

    def test_an_unapplied_lesson_keeps_the_retro_open(self):
        (self.project / "work" / "snap.py").unlink()
        self.retro("")
        inbox = self.project / "learning" / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "a.md").write_text("---\nscope: editbay\nstatus: new\n---\nCheck the title.\n", encoding="utf-8")
        r = self.scan()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("RETRO.md row 1 (beat-sheet): hold the card", r.stdout)
        self.assertNotIn("row 2", r.stdout)
        self.assertIn("learning/inbox/a.md", r.stdout)
        self.retro("abc1234")
        (inbox / "a.md").write_text("---\nscope: editbay\nstatus: applied abc1234\n---\n", encoding="utf-8")
        r = self.scan()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_plugin_user_keeps_the_lessons_and_gets_an_issue_text(self):
        """No checkout to merge into: the next brief prints the lesson, the scan is clean, and there is a text to file."""
        self.retro("")
        env = {"EDITBAY_CONFIG": str(self.dir / "settings" / "config.json")}
        r = run("retro_scan.py", self.project, "--editbay", self.editbay, "--save", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"https://github\.com/\S+/issues/new")
        issue = (self.project / "ISSUE.md").read_text(encoding="utf-8")
        self.assertIn("## hold the card", issue)
        self.assertIn("- What happened: said twice", issue)
        self.assertIn("snap.py", issue)
        self.assertNotIn("only this video's colour", issue)
        self.assertEqual((self.dir / "settings" / "scripts" / "snap.py").read_text(encoding="utf-8"), SNAP)
        again = run("retro_scan.py", self.project, "--editbay", self.editbay, env=env)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        following = self.dir / "next"
        following.mkdir()
        (following / "request.md").write_text("Make a short video.", encoding="utf-8")
        brief = run("edit_brief.py", "start", following / "EDIT.md", env=env)
        self.assertIn("- beat-sheet: hold the card (rule added)", brief.stdout, brief.stderr)

    def test_the_branch_is_opened_with_the_scripts_in_it(self):
        tree = self.dir / "tree"
        r = self.scan("--branch", "retro-demo", "--worktree", tree)
        self.assertEqual((tree / "tools" / "snap.py").read_text(encoding="utf-8"), SNAP, r.stdout + r.stderr)
        self.assertEqual(git(tree, "branch", "--show-current").strip(), "retro-demo")
        self.assertEqual(git(self.editbay, "branch", "--show-current").strip(), "main")


if __name__ == "__main__":
    unittest.main()
