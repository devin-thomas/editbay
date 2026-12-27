"""short-form-clip-pipeline: gates, health check, scoreboard, dashboard, cleanup (tools/clip_pipeline.py).

Run from the editbay root: python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import csv
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/short-form-clip-pipeline"
TOOL = ROOT / "tools/clip_pipeline.py"
SPEC = importlib.util.spec_from_file_location("clip_pipeline", TOOL)
cp = importlib.util.module_from_spec(SPEC)
sys.modules["clip_pipeline"] = cp
sys.path.insert(0, str(TOOL.parent))
SPEC.loader.exec_module(cp)

CANDIDATES = json.loads((SKILL / "fixtures/candidates.json").read_text(encoding="utf-8"))
POSTS = SKILL / "fixtures/posts.json"
NOW = "2026-11-20T16:00:00Z"


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, cwd=cwd, encoding="utf-8", errors="replace")


class GateTests(unittest.TestCase):
    def setUp(self):
        self.policy = dict(cp.DEFAULT_POLICY)
        self.by_id = {c["id"]: c for c in CANDIDATES}

    def gate(self, cid, **overrides):
        return cp.gate_candidate({**self.by_id[cid], **overrides}, {**self.policy, **overrides.pop("policy", {})})

    def test_owned_clip_waits_for_human_until_enough_approvals(self):
        d = cp.gate_candidate(self.by_id["C-001"], self.policy)
        self.assertEqual(d["decision"], "needs_human_approval")
        approved = {**self.policy, "approved_posts_so_far": 3}
        self.assertEqual(cp.gate_candidate(self.by_id["C-001"], approved)["decision"], "ready_for_dry_run_schedule")

    def test_third_party_stream_clip_needs_consent_not_rejection(self):
        d = cp.gate_candidate(self.by_id["C-006"], self.policy)
        self.assertEqual(d["decision"], "needs_consent")
        self.assertEqual(d["reasons"], [])
        self.assertTrue(any("consent" in n for n in d["notes"]))
        # even after the approval count is met, consent is still required
        approved = {**self.policy, "approved_posts_so_far": 3}
        self.assertEqual(cp.gate_candidate(self.by_id["C-006"], approved)["decision"], "needs_consent")

    def test_consent_on_file_turns_the_same_clip_into_a_normal_candidate(self):
        c = {**self.by_id["C-006"], "source_type": "creator_consent", "consent_ref": "DM 2026-11-20"}
        approved = {**self.policy, "approved_posts_so_far": 3}
        self.assertEqual(cp.gate_candidate(c, approved)["decision"], "ready_for_dry_run_schedule")

    def test_game_footage_is_not_rejected_per_se(self):
        approved = {**self.policy, "approved_posts_so_far": 3}
        d = cp.gate_candidate(self.by_id["C-003"], approved)
        self.assertEqual(d["decision"], "ready_for_dry_run_schedule")
        self.assertEqual(d["monetization"], "allowed")

    def test_non_commercial_publisher_policy_asks_the_owner_instead_of_rejecting(self):
        approved = {**self.policy, "approved_posts_so_far": 3}
        d = cp.gate_candidate(self.by_id["C-005"], approved)
        self.assertEqual(d["decision"], "needs_human_approval")
        self.assertEqual(d["monetization"], "tolerated-not-licensed")
        self.assertTrue(any("not licensed" in n for n in d["notes"]))
        accepted = {**self.by_id["C-005"], "owner_accepted_publisher_risk": True}
        self.assertEqual(cp.gate_candidate(accepted, approved)["decision"], "ready_for_dry_run_schedule")

    def test_unmonetized_game_footage_needs_no_risk_acceptance(self):
        approved = {**self.policy, "approved_posts_so_far": 3}
        c = {**self.by_id["C-005"], "monetized": False}
        d = cp.gate_candidate(c, approved)
        self.assertEqual(d["decision"], "ready_for_dry_run_schedule")
        self.assertEqual(d["monetization"], "allowed")

    def test_game_footage_must_record_the_policy_it_relies_on(self):
        d = cp.gate_candidate(self.by_id["C-012"], self.policy)
        self.assertEqual(d["decision"], "reject")
        self.assertTrue(any("publisher_policy_url" in r for r in d["reasons"]))
        bad = {**self.by_id["C-003"], "publisher_policy": "probably_fine"}
        self.assertTrue(any("publisher_policy must be one of" in r for r in cp.gate_candidate(bad, self.policy)["reasons"]))

    def test_campaign_clip_requires_brief_authorization_and_rules_check(self):
        approved = {**self.policy, "approved_posts_so_far": 3}
        self.assertEqual(cp.gate_candidate(self.by_id["C-004"], approved)["decision"], "ready_for_dry_run_schedule")
        for key, value in (("campaign_ref", ""), ("campaign_footage_authorized", False), ("campaign_rules_checked", False)):
            c = {**self.by_id["C-004"], key: value}
            d = cp.gate_candidate(c, approved)
            self.assertEqual(d["decision"], "reject", key)
            self.assertTrue(any(r.startswith("rights") for r in d["reasons"]), key)

    def test_creator_rewards_needs_a_minute_and_no_sponsor(self):
        d = cp.gate_candidate(self.by_id["C-013"], self.policy)
        self.assertEqual(d["decision"], "reject")
        long_ok = {**self.by_id["C-013"], "duration_s": 75}
        self.assertEqual(cp.gate_candidate(long_ok, {**self.policy, "approved_posts_so_far": 3})["decision"], "ready_for_dry_run_schedule")
        sponsored = {**long_ok, "sponsored": True}
        self.assertTrue(any("sponsored" in r for r in cp.gate_candidate(sponsored, self.policy)["reasons"]))

    def test_fan_mode_blocks_monetization_and_requires_credit(self):
        fan = {**self.policy, "rights_mode": "fan-noncommercial", "approved_posts_so_far": 3}
        d = cp.gate_candidate(self.by_id["C-006"], fan)
        self.assertEqual(d["decision"], "ready_for_dry_run_schedule")
        self.assertEqual(d["monetization"], "blocked")
        no_credit = {**self.by_id["C-006"], "credit": ""}
        self.assertEqual(cp.gate_candidate(no_credit, fan)["decision"], "reject")

    def test_consent_needs_a_reference(self):
        c = {**self.by_id["C-002"]}
        c.pop("consent_ref")
        self.assertEqual(cp.gate_candidate(c, self.policy)["decision"], "reject")

    def test_each_failure_gate_rejects_with_its_own_reason(self):
        expect = {"C-007": "dedupe", "C-008": "subject", "C-009": "freshness", "C-010": "edits", "C-011": "content"}
        for cid, word in expect.items():
            d = cp.gate_candidate(self.by_id[cid], self.policy)
            self.assertEqual(d["decision"], "reject", cid)
            self.assertTrue(any(r.startswith(word) for r in d["reasons"]), (cid, d["reasons"]))

    def test_caption_only_edit_is_not_a_transformation(self):
        d = cp.gate_candidate(self.by_id["C-010"], self.policy)
        self.assertTrue(any("edits" in r for r in d["reasons"]))
        self.assertTrue(any("qa" in r for r in d["reasons"]))

    def test_unknown_source_and_missing_age_fail_closed(self):
        c = {**self.by_id["C-001"], "source_type": "found_online"}
        c.pop("age_hours")
        reasons = cp.gate_candidate(c, self.policy)["reasons"]
        self.assertTrue(any("unknown source_type" in r for r in reasons))
        self.assertTrue(any("age_hours missing" in r for r in reasons))

    def test_unknown_policy_key_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.json"
            path.write_text('{"max_age": 5}', encoding="utf-8")
            with self.assertRaises(SystemExit):
                cp.merged_policy(str(path))


class HealthTests(unittest.TestCase):
    def test_statuses(self):
        policy = dict(cp.DEFAULT_POLICY)
        now = cp.parse_time(NOW)
        posts = {p["id"]: cp.health_post(p, policy, now) for p in json.loads(POSTS.read_text(encoding="utf-8"))}
        self.assertEqual(posts["P-001"]["status"], "ok")
        self.assertEqual(posts["P-003"]["status"], "stuck")
        self.assertIn("ask a person", posts["P-003"]["action"])
        self.assertEqual(posts["P-004"]["status"], "too_early")
        self.assertEqual(posts["P-005"]["status"], "scheduled")
        self.assertAlmostEqual(posts["P-001"]["share_rate"], 31 / 1240, places=4)
        self.assertIsNone(posts["P-005"]["share_rate"])

    def test_boundary_is_exactly_one_hour_and_twenty_plays(self):
        policy = dict(cp.DEFAULT_POLICY)
        now = cp.parse_time("2026-11-20T01:00:00Z")
        post = {"id": "x", "posted_at": "2026-11-20T00:00:00Z", "plays": 20}
        self.assertEqual(cp.health_post(post, policy, now)["status"], "ok")
        self.assertEqual(cp.health_post({**post, "plays": 19}, policy, now)["status"], "stuck")
        self.assertEqual(cp.health_post({**post, "plays": 0, "posted_at": "2026-11-20T00:01:00Z"}, policy, now)["status"], "too_early")


class PauseTests(unittest.TestCase):
    def results(self, statuses):
        posts, res = [], []
        for i, st in enumerate(statuses):
            posts.append({"id": f"p{i}", "posted_at": f"2026-11-20T0{i}:00:00Z"})
            res.append({"id": f"p{i}", "platform": "instagram", "status": st})
        return res, posts

    def test_two_stuck_in_a_row_recommends_pause(self):
        res, posts = self.results(["ok", "stuck", "stuck"])
        self.assertEqual(cp.pause_platforms(res, posts, 2), ["instagram"])

    def test_stuck_then_ok_or_single_stuck_does_not(self):
        res, posts = self.results(["stuck", "ok"])
        self.assertEqual(cp.pause_platforms(res, posts, 2), [])
        res, posts = self.results(["stuck"])
        self.assertEqual(cp.pause_platforms(res, posts, 2), [])

    def test_too_early_posts_are_not_judged(self):
        res, posts = self.results(["stuck", "stuck", "too_early"])
        self.assertEqual(cp.pause_platforms(res, posts, 2), ["instagram"])

    def test_fixture_has_no_pause(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "h.json"
            self.assertEqual(run("health", str(POSTS), "--now", NOW, "--out", str(out)).returncode, 0)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["pause_recommended"], [])


class CliTests(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            r = run("gate", str(SKILL / "fixtures/candidates.json"), "--out", str(t / "d.json"))
            self.assertEqual(r.returncode, 0, r.stderr)
            summary = json.loads((t / "d.json").read_text(encoding="utf-8"))["summary"]
            self.assertEqual(summary, {"needs_human_approval": 5, "needs_consent": 1, "reject": 7})
            r = run("health", str(POSTS), "--now", NOW, "--out", str(t / "h.json"))
            self.assertEqual(r.returncode, 0, r.stderr)
            r = run("scoreboard", str(t / "h.json"), "--out", str(t / "s.csv"))
            self.assertEqual(r.returncode, 0, r.stderr)
            with (t / "s.csv").open() as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["id"], "P-001")
            self.assertEqual(rows[-1]["id"], "P-005")
            r = run("dashboard", "--decisions", str(t / "d.json"), "--health", str(t / "h.json"), "--lessons", str(SKILL / "fixtures/lessons.txt"), "--out", str(t / "dash.html"))
            self.assertEqual(r.returncode, 0, r.stderr)
            page = (t / "dash.html").read_text(encoding="utf-8")
            self.assertIn("SAMPLE DATA", page)
            self.assertIn("P-003 is stuck", page)
            self.assertIn("role=\"tab\"", page)

    def test_dashboard_escapes_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            bad = [{**CANDIDATES[0], "title": "<script>alert(1)</script>"}]
            (t / "c.json").write_text(json.dumps(bad), encoding="utf-8")
            run("gate", str(t / "c.json"), "--out", str(t / "d.json"))
            run("health", str(POSTS), "--now", NOW, "--out", str(t / "h.json"))
            run("dashboard", "--decisions", str(t / "d.json"), "--health", str(t / "h.json"), "--out", str(t / "x.html"))
            page = (t / "x.html").read_text(encoding="utf-8")
            self.assertNotIn("<script>alert(1)", page)
            self.assertIn("&lt;script&gt;alert(1)", page)

    def test_bad_input_exits_nonzero_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "posts.json"
            bad.write_text('[{"id": "a"}]', encoding="utf-8")
            r = run("health", str(bad), "--out", str(Path(tmp) / "h.json"))
            self.assertEqual(r.returncode, 2)
            self.assertIn("ERROR", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_missing_input_file_exits_2_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run("gate", str(Path(tmp) / "missing.json"), "--out", str(Path(tmp) / "d.json"))
            self.assertEqual(r.returncode, 2)
            self.assertIn("ERROR", r.stderr)
            self.assertNotIn("Traceback", r.stderr)


class CleanupTests(unittest.TestCase):
    def test_dry_run_by_default_and_apply_deletes_only_old_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            old, new, kept = t / "old.mp4", t / "new.mp4", t / "scoreboard.csv"
            for p in (old, new, kept):
                p.write_text("x", encoding="utf-8")
            past = time.time() - 30 * 3600
            for p in (old, kept):
                os.utime(p, (past, past))
            r = run("cleanup", str(t), "--keep", "scoreboard.csv")
            self.assertIn("would delete", r.stdout)
            self.assertTrue(old.exists())
            r = run("cleanup", str(t), "--keep", "scoreboard.csv", "--apply")
            self.assertFalse(old.exists())
            self.assertTrue(new.exists())
            self.assertTrue(kept.exists())

    def test_missing_directory_fails(self):
        self.assertNotEqual(run("cleanup", "/nonexistent-dir-xyz").returncode, 0)


if __name__ == "__main__":
    unittest.main()
