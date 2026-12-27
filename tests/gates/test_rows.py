"""Gate rows of tools/verify_report.py that need no full run, each on a good and on a bad input."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report_project as rp  # noqa: E402
from report_project import project, start as setUpModule, stop as tearDownModule  # noqa: E402,F401
from media import clip  # noqa: E402

import edit_project  # noqa: E402
import verify_report  # noqa: E402


class Rows(unittest.TestCase):
    """Rows that need no render: each on a good and a bad input."""

    def test_only_names_are_given_to_the_transcriber(self):
        said = [(0, 1, w) for w in "We built Harbor with Ada. Every render passes, and I'm glad".split()]
        self.assertEqual(["Harbor", "Ada"], verify_report.proper_names(said))

    def test_debug_labels(self):
        faults = lambda html: verify_report.check_debug_labels(SimpleNamespace(html=html)).faults
        self.assertEqual([], faults("<div class='card'>Ship it</div>"))
        self.assertTrue(faults("<div data-debug class='tc'>C04 0:12</div>"))

    def test_disclosure_only_where_the_brief_puts_it_on_screen(self):
        line = "Narrated with a voice model trained on the creator's own voice."
        root = project("disclosure")
        video = clip(root / "renders" / "v.mp4", audio=rp.SOUND)
        for brief, expected in ((f'- Voice: clone. Disclosure in the description: "{line}"', None),
                                (f'- Voice: clone. Disclosure on the end card: "{line}"', line)):
            (root / "EDIT.md").write_text(brief, encoding="utf-8")
            self.assertEqual(expected, edit_project.Project(video).disclosure())
        faults = lambda html: verify_report.check_disclosure(SimpleNamespace(html=html, disclosure=lambda: line)).faults
        self.assertEqual([], faults(f"<p>Narrated with a <b>voice model</b> trained on the creator's own voice.</p>"))
        self.assertTrue(faults("<p>Thanks for watching</p>"))

    def test_review_notes_need_a_state_and_evidence(self):
        notes = rp.DIR / "notes.json"
        faults = lambda *rows: (notes.write_text(json.dumps(rows), encoding="utf-8"), verify_report.check_notes(SimpleNamespace(notes=notes)).faults)[1]
        done = {"id": "a", "state": "done", "evidence": "0:12", "words": "slower"}
        self.assertEqual([], faults(done))
        self.assertEqual(2, len(faults(done, {**done, "id": "b", "evidence": ""}, {**done, "id": "c", "state": "open"})))

    def test_a_cut_changed_after_it_was_accepted(self):
        edl = rp.DIR / "edl.json"
        edl.write_text("{}", encoding="utf-8")
        run = lambda digest: verify_report.check_lock(SimpleNamespace(edl=str(edl), lock={"edl_sha256": digest, "accepted_by": "the creator"})).faults
        self.assertEqual([], run(edit_project.sha256(edl)))
        self.assertTrue(run("0" * 64))

    def test_a_tool_that_crashes_is_reported_as_the_tool(self):
        crash = 'Traceback (most recent call last):\n  File "x.py", line 1\nModuleNotFoundError: No module named \'x\''
        for name, text, says in (("jitter", crash, "ModuleNotFoundError"), ("hyperframes-check", crash, "ModuleNotFoundError"),
                                 ("jitter", "no Chrome found: install it", "no Chrome found")):
            row = next(g for g in verify_report.GATES if g.name == name)
            with mock.patch.object(verify_report, "run_tool", return_value=(1, text)):
                result = verify_report.measure(row, SimpleNamespace(video="v.mp4", hf="hf", file=str, write=lambda *a: None))
            self.assertTrue(result.broken)
            self.assertIn(f"stopped before it measured anything: {says}", result.faults[0])

    def test_style_numbers(self):
        style = rp.DIR / "acceptance.json"
        style.write_text(json.dumps({"longest_shot": [0, 6], "cuts_per_min": [10, 60]}), encoding="utf-8")
        frames = lambda *ends: {"cuts_per_min": 24, "shots": [{"start": a, "end": b} for a, b in zip((0, *ends), ends)]}
        run = lambda f: verify_report.check_style(SimpleNamespace(style=style, frames=f)).faults
        self.assertEqual([], run(frames(4, 9, 14)))
        self.assertIn("40 s longest shot", run(frames(4, 44))[0])

    def test_every_gate_has_a_planted_fault(self):
        """A new row in GATES needs its fault in tests/: this names the row that has none."""
        covered = " ".join(p.read_text(encoding="utf-8") for p in Path(__file__).parents[1].rglob("test_*.py"))
        proof = {"editbay-version": "check_version", "debug-labels": "check_debug_labels", "preview": "--stills", "av-qa": "still picture",
                 "planned-flashes": '"flash"', "seams": '"seam"', "mix-offset": "100 ms late", "style": "check_style", "disclosure": "check_disclosure",
                 "review-notes": "check_notes", "cut-lock": "check_lock", "beat-align": "test_cuts_off_the_beat", "keep-edges": "keep_edges",
                 "face-clear": "face_clear", "hyperframes-check": "check_composition", "text": "text_check", "leak": '"leak"',
                 "end-card": '"end-card"', "request": '"request"', "word-times": "word_times_away", "caption-look": "test_a_caption_on_the_face_fails"}
        lone = [g.name for g in verify_report.GATES if os.path.isfile(verify_report.tool_path(g.tool)) and proof.get(g.name, f'"{g.name}"') not in covered]
        self.assertEqual([], lone)


if __name__ == "__main__":
    unittest.main()
