"""Critic rounds (tools/critic_gate.py): opened on a verified render, held to a reference when it is a promo, and bounded."""
import json
from pathlib import Path
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media import clip, folder, tool  # noqa: E402

import critic_gate  # noqa: E402
import edit_project  # noqa: E402
import records  # noqa: E402

CLEAN = "# Round 1 findings\n\n## Findings\n| id | sev | at | problem | evidence | suggested fix |\n|---|---|---|---|---|---|\n| F1 | P1 | 0:02 | flat | frame | light it |\n"
BROKEN = CLEAN + "| F2 | P0 | 0:04 | the total reads 1,20 | frame 120 | fix the number |\n"


def side(*winners):
    return "\n## Side by side\n| what | render | reference | better | why |\n|---|---|---|---|---|\n" + "".join(
        f"| moment {k} | plain | deep | {w} | camera |\n" for k, w in enumerate(winners))


def setUpModule():
    global DIR, RENDER, REFERENCE
    DIR = folder()
    RENDER = clip(DIR / "review.mp4")
    REFERENCE = clip(DIR / "reference.mp4", cuts=(0.7, 1.4, 2.1, 2.8, 3.5, 4.2))


class CriticRounds(unittest.TestCase):
    def setUp(self):
        self.project = Path(folder())
        self.root = self.project / "qa" / "critic"
        self.root.mkdir(parents=True)
        config = mock.patch.dict("os.environ", EDITBAY_RECORDS=str(self.project / "records.jsonl"))
        config.start()
        self.addCleanup(config.stop)
        self.checked("PASS")

    def checked(self, verdict):
        records.add(self.project, "check", sha256=edit_project.sha256(RENDER), verdict=verdict, when="2999")

    def gate(self, *args):
        return tool("critic_gate.py", self.root, *args)

    def open(self, findings, *args):
        code, text = self.gate("--render", RENDER, *args)
        self.assertEqual(0, code, text)
        Path(text.strip(), "findings.md").write_text(findings, encoding="utf-8")
        return Path(text.strip())

    def test_a_promo_opens_with_its_reference_measured_beside_it(self):
        code, text = self.gate("--render", RENDER, "--kind", "promo")
        self.assertEqual(1, code)
        self.assertIn("--reference FILE", text)
        self.assertFalse((self.root / "round-1").exists())
        folder = self.open("", "--kind", "promo", "--reference", REFERENCE)
        self.assertRegex((folder / "compare.md").read_text(encoding="utf-8"), r"cuts a minute \| 24\.0 \| 72\.0")

    def test_losing_to_the_reference_blocks_a_clean_promo(self):
        promo = ("--kind", "promo", "--reference", REFERENCE)
        self.open(CLEAN + side("reference", "reference", "render"), *promo)
        code, text = self.gate("--verdict")
        self.assertEqual((1, "ONE MORE PASS"), (code, text.splitlines()[0]))
        self.assertIn("loses to its reference 2 to 1", text)
        self.open(CLEAN + side("render", "even", "render"), *promo)
        self.assertEqual((0, "SHIP"), (lambda c, t: (c, t.strip()))(*self.gate("--verdict")))
        self.open(CLEAN, *promo)
        self.assertIn("side-by-side table is empty", self.gate("--verdict")[1])

    def test_only_a_p0_blocks_an_explainer_and_the_last_round_ends_it(self):
        self.open(CLEAN)
        self.assertEqual(0, self.gate("--verdict")[0])
        self.open(BROKEN)
        self.assertIn("ONE MORE PASS\n- F2 at 0:04", self.gate("--verdict")[1])
        self.open(BROKEN)
        self.assertIn("STOP: CAP REACHED\n- F2", self.gate("--verdict")[1])
        self.assertIn("CAP REACHED: 3 of 3", self.gate("--render", RENDER)[1])

    def test_a_render_without_a_passing_report_is_verified_first(self):
        shutil.rmtree(self.project / ".editbay")
        (self.project / "records.jsonl").unlink()
        (self.root.parent / "report.json").write_text(json.dumps({"sha256": edit_project.sha256(RENDER), "verdict": "PASS"}), encoding="utf-8")
        for code, opened in ((1, False), (0, True)):
            with mock.patch.object(critic_gate, "tool", wraps=critic_gate.tool) as run:
                run.side_effect = lambda name, *a: mock.Mock(returncode=code, stdout="FAIL spike", stderr="") if name == "verify_report.py" else mock.DEFAULT
                self.assertEqual(0 if opened else 1, self.gate("--render", RENDER)[0])
            self.assertEqual(opened, (self.root / "round-1").exists())

    def test_a_round_made_by_hand_gets_no_verdict(self):
        by_hand = self.root / "round-1"
        by_hand.mkdir()
        (by_hand / "inputs.json").write_text(json.dumps({"render": str(RENDER), "sha256": edit_project.sha256(RENDER), "kind": "explainer"}), encoding="utf-8")
        (by_hand / "findings.md").write_text(CLEAN, encoding="utf-8")
        (self.root / "rounds.json").write_text(json.dumps({"cap": 3, "stop_at": None, "owner_quote": None, "rounds": [{"round": 1, "opened": "2026-12-29T05:17", "last": False}]}), encoding="utf-8")
        code, text = self.gate("--verdict")
        self.assertEqual(1, code, text)
        self.assertNotIn("SHIP", text)
        self.assertIn("--render FILE", text)

    def test_a_verdict_is_given_once(self):
        folder = self.open(BROKEN)
        self.assertIn("ONE MORE PASS", self.gate("--verdict")[1])
        (folder / "findings.md").write_text(CLEAN, encoding="utf-8")
        code, text = self.gate("--verdict")
        self.assertEqual(1, code)
        self.assertNotIn("SHIP", text)
        self.assertEqual(["ONE MORE PASS"], [e["verdict"] for e in records.read(self.project, "critic-verdict")])

    def test_a_folder_it_was_stopped_in_uses_up_no_round(self):
        for n in (1, 2, 3):
            (self.root / f"round-{n}").mkdir()
        self.assertEqual("round-4", self.open(CLEAN).name)
        self.assertEqual("SHIP", self.gate("--verdict")[1].strip())

    def test_the_folder_holds_the_brief_and_the_earlier_findings(self):
        (self.project / "EDIT.md").write_text("# EDIT: Harbor walk\n\n- Goal: sell the walk\n- Audience: visitors\n", encoding="utf-8")
        (self.project / "request.md").write_text("Make it feel like morning.\n", encoding="utf-8")
        self.open(BROKEN)
        self.gate("--verdict")
        second = self.open(CLEAN)
        brief = (second / "brief.md").read_text(encoding="utf-8")
        for wanted in ("# Harbor walk", "- Goal: sell the walk", "> Make it feel like morning."):
            self.assertIn(wanted, brief)
        self.assertEqual(BROKEN, (second / "round-1-findings.md").read_text(encoding="utf-8"))

    def test_more_rounds_take_the_owners_words_and_time_stops_them(self):
        self.assertEqual(1, self.gate("--cap", 4, "--status")[0])
        self.assertEqual(0, self.gate("--cap", 4, "--owner-quote", "keep going until Friday", "--status")[0])
        self.assertIn("has passed", self.gate("--render", RENDER, "--stop-at", "2020-01-01T00:00")[1])
        self.assertIn("never later", self.gate("--stop-at", "2999-01-01T00:00", "--status")[1])


if __name__ == "__main__":
    unittest.main()
