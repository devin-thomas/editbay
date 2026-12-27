import json
import shutil
import tempfile
import unittest
from pathlib import Path

from media_delivery import run

SENTENCE = "Here is the trick. You hold the button and then you wait. That is all."


class ClipEdges(unittest.TestCase):
    """A clip starts and ends on a sentence; the length gives way."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        words = [{"text": t, "start": round(i * 0.5, 2), "end": round(i * 0.5 + 0.4, 2)}
                 for i, t in enumerate(SENTENCE.split())]
        (self.dir / "words.json").write_text(json.dumps(words), encoding="utf-8")

    def gate(self, start, end):
        candidate = {"id": "c1", "title": "t", "source_type": "own", "age_hours": 1, "subject_verified": True,
                     "edits": ["hook"], "words": "words.json", "start_s": start, "end_s": end,
                     "qa": {k: True for k in ("hook", "payoff", "no_watermark", "no_chat_overlay", "end_frames_clean")}}
        path = self.dir / "candidates.json"
        path.write_text(json.dumps([candidate]), encoding="utf-8")
        r = run("clip_pipeline.py", "gate", path, "--out", self.dir / "decisions.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads((self.dir / "decisions.json").read_text(encoding="utf-8"))["decisions"][0]

    def test_a_range_ending_on_and_is_rejected_with_the_sentence_end(self):
        # words 4-8: "You hold the button and"
        decision = self.gate(2.0, 4.4)
        self.assertEqual(decision["decision"], "reject")
        self.assertIn("edges: ends mid-sentence on 'and'; set end_s 5.9", decision["reasons"])

    def test_a_range_starting_mid_sentence_is_rejected_with_the_sentence_start(self):
        decision = self.gate(3.0, 5.9)
        self.assertIn("edges: starts mid-sentence on 'the'; set start_s 2.0", decision["reasons"])

    def test_whole_sentences_pass_the_edge_gate(self):
        decision = self.gate(2.0, 5.9)
        self.assertEqual([r for r in decision["reasons"] if r.startswith("edges")], [])
        self.assertEqual(decision["decision"], "needs_human_approval")


if __name__ == "__main__":
    unittest.main()
