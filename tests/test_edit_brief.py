"""The edit brief holds the whole request and is finished when every sentence points at a file (tools/edit_brief.py)."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

TOOL = pathlib.Path(__file__).resolve().parents[1] / "tools" / "edit_brief.py"
REQUEST = ("Make the trailer for the console version first. Then make a vertical cut for phones.\n"
           "- Use my own instrumental, e.g. the slow one\n"
           "It should feel like a launch day!")


def run(*args):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


class EditBriefTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.request = self.dir / "request.md"
        self.request.write_text(REQUEST, encoding="utf-8")
        self.brief = self.dir / "EDIT.md"
        r = run("start", self.brief, "--title", "Launch", "--watched-on", "desktop,phone")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def fill(self, orders=("1", "2", "3", "4"), files=None):
        files = files or ["`deliver/console.mp4`", "`deliver/vertical.mp4`", "`sound/bed.wav`", "`deliver/console.mp4` @ 0:00-0:05"]
        text = self.brief.read_text(encoding="utf-8")
        for n, (f, o) in enumerate(zip(files, orders), 1):
            line = next(l for l in text.splitlines() if l.startswith(f"| {n} |"))
            text = text.replace(line, line.replace(" |  |  |", f" | {f} | {o} |"))
        for key in ("Goal", "Audience", "Why it matters to them"):
            text = text.replace(f"- {key}:", f"- {key}: something specific", 1)
        text = text.replace("1. \n2. \n3. \n", "1. The first frame is the jump\n2. A number\n3. A question\n")
        self.brief.write_text(text, encoding="utf-8")

    def check(self, *args):
        r = run("check", self.brief, *args)
        return r.returncode, r.stdout + r.stderr

    def test_start_quotes_every_sentence_and_sets_the_frame_from_the_viewing_device(self):
        text = self.brief.read_text(encoding="utf-8")
        for words in ("Make the trailer for the console version first.", "Then make a vertical cut for phones.",
                      "Use my own instrumental, e.g. the slow one", "It should feel like a launch day!"):
            self.assertIn(f'"{words}"', text)
        self.assertIn("1920x1080", text)
        self.assertIn("1080x1920", text)
        self.assertRegex(text, r"First draft by: \d{4}-\d\d-\d\d \d{1,2}:\d\d [AP]M")

    def test_a_filled_brief_passes(self):
        self.fill()
        self.assertEqual(self.check()[0], 0, self.check()[1])

    def test_a_dropped_sentence_is_named_and_start_puts_it_back(self):
        self.fill()
        kept = [l for l in self.brief.read_text(encoding="utf-8").splitlines(True) if "console version first" not in l]
        self.brief.write_text("".join(kept), encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("Make the trailer for the console version first.", out)
        self.assertEqual(run("start", self.brief).returncode, 0)
        text = self.brief.read_text(encoding="utf-8")
        self.assertIn("console version first", text)
        self.assertIn("something specific", text)

    def test_the_first_deliverable_named_is_built_first(self):
        self.fill(orders=("3", "1", "2", "4"))
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("deliver/console.mp4", out)

    def test_a_row_with_words_in_place_of_a_file_fails(self):
        self.fill(files=["to be decided", "`deliver/vertical.mp4`", "`sound/bed.wav`", "`deliver/console.mp4`"])
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("row 1", out)

    def test_a_section_the_brief_does_not_have_moves_into_the_request(self):
        for extra in ("## Later\n\nThe console version\n\n", "- Phase two: the console version\n\n"):
            self.fill()
            text = self.brief.read_text(encoding="utf-8")
            self.brief.write_text(text.replace("## Hooks", extra + "## Hooks", 1), encoding="utf-8")
            code, out = self.check()
            self.assertEqual(code, 1)
            self.assertIn("into \"The request\"", out)

    def test_a_missing_why_it_matters_or_third_hook_fails(self):
        self.fill()
        text = self.brief.read_text(encoding="utf-8")
        self.brief.write_text(text.replace("- Why it matters to them: something specific", "- Why it matters to them:")
                              .replace("3. A question", "3. "), encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("Why it matters to them", out)
        self.assertIn("2 hooks", out)

    def test_a_landscape_frame_for_a_phone_fails(self):
        self.fill()
        text = self.brief.read_text(encoding="utf-8")
        self.brief.write_text(text.replace("1920x1080, 1080x1920", "1920x1080"), encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("1080x1920", out)

    def test_finished_needs_every_file_on_disk(self):
        self.fill()
        code, out = self.check("--finished")
        self.assertEqual(code, 1)
        self.assertIn("deliver/vertical.mp4", out)
        for f in ("deliver/console.mp4", "deliver/vertical.mp4", "sound/bed.wav"):
            (self.dir / f).parent.mkdir(exist_ok=True)
            (self.dir / f).write_bytes(b"x")
        self.assertEqual(self.check("--finished")[0], 0, self.check("--finished")[1])

    def test_an_input_waiting_on_the_creator_needs_a_stand_in(self):
        self.fill()
        text = self.brief.read_text(encoding="utf-8")
        head = "|---|---|---|\n"
        self.brief.write_text(text.replace(head, head + "| Final logo |  | `assets/logo.svg` |\n"), encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("Final logo", out)

    def test_outline_points_come_from_what_the_host_made(self):
        self.fill()
        text = self.brief.read_text(encoding="utf-8")
        self.brief.write_text(text.replace("- Host has made or used:", "- Host has made or used: budget app; launch site"), encoding="utf-8")
        outline = ("# Outline\n\n## Hook\n\n- a\n- b\n- c\n\n## Why it matters to you\n\n- hours\n\n## Key points\n\n"
                   "| Point | From the host's own work | On screen |\n|---|---|---|\n"
                   "| Ship early | launch site | the site |\n| Pick one tool | %s | a card |\n")
        path = self.dir / "outline.md"
        path.write_text(outline % "budget app", encoding="utf-8")
        self.assertEqual(self.check()[0], 0, self.check()[1])
        path.write_text(outline % "weather demo", encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1)
        self.assertIn("weather demo", out)

    def test_handoff_pins_hashes_and_names_the_commit_command_for_an_uncommitted_file(self):
        git = lambda *a: subprocess.run(["git", "-C", str(self.dir), "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                                        capture_output=True, check=True)
        git("init", "-q")
        (self.dir / "script.md").write_text("words", encoding="utf-8")
        (self.dir / "take.mov").write_bytes(b"footage")
        text = self.brief.read_text(encoding="utf-8")
        self.brief.write_text(text.replace("- Sources:", "- Sources: `script.md`, `take.mov`"), encoding="utf-8")
        r = run("handoff", self.brief)
        self.assertEqual(r.returncode, 1)
        self.assertIn("git add script.md", r.stdout)
        git("add", "script.md", "EDIT.md", "request.md")
        git("commit", "-qm", "inputs")
        r = run("handoff", self.brief)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        files = {f["path"]: f for f in json.loads((self.dir / "handoff.json").read_text(encoding="utf-8"))["files"]}
        self.assertEqual(len(files["take.mov"]["sha256"]), 64)
        self.assertEqual(len(files["script.md"]["commit"]), 40)


if __name__ == "__main__":
    unittest.main()
