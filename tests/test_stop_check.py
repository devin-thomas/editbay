"""The plugin's Stop hook (tools/stop_check.py): one word before a turn ends on a delivered video nobody checked."""
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from media_delivery import ROOT, TOOLS

import records  # noqa: E402  media_delivery puts tools/ on the path
from edit_project import sha256  # noqa: E402


class StopCheck(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.env = {**os.environ, "EDITBAY_RECORDS": str(self.dir / "user" / "records.jsonl")}
        self.job, self.session = self.dir / "job", "s1"
        (self.job / "deliver").mkdir(parents=True)
        (self.job / "request.md").write_text("Three charts.\n", encoding="utf-8")
        self.video = self.job / "deliver" / "charts.mp4"
        self.transcript = self.dir / "t.jsonl"
        self.starts(-60)

    def starts(self, seconds):
        at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)
        self.transcript.write_text(json.dumps({"type": "summary"}) + "\n" + json.dumps({"timestamp": at.isoformat().replace("+00:00", "Z")}) + "\n", encoding="utf-8")

    def stop(self, cwd=None, **more):
        event = {"session_id": self.session, "transcript_path": str(self.transcript), "cwd": str(cwd or self.job), "stop_hook_active": False, **more}
        r = subprocess.run([sys.executable, str(TOOLS / "stop_check.py")], input=json.dumps(event), capture_output=True, text=True, encoding="utf-8", env=self.env)
        self.assertEqual(0, r.returncode, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def test_a_video_copied_into_deliver_sends_the_agent_back_once(self):
        self.assertIsNone(self.stop())                  # nothing is delivered yet
        self.video.write_bytes(b"one")
        said = self.stop()
        self.assertEqual("block", said["decision"])
        self.assertIn("deliver/charts.mp4", said["reason"])
        self.assertIn("editbay.py", said["reason"])
        self.assertIsNone(self.stop(stop_hook_active=True))
        self.video.write_bytes(b"two")                  # another file is another question
        self.assertEqual("block", self.stop()["decision"])

    def test_a_checked_video_ends_the_turn(self):
        self.video.write_bytes(b"one")
        os.environ["EDITBAY_RECORDS"], before = self.env["EDITBAY_RECORDS"], os.environ.get("EDITBAY_RECORDS")
        self.addCleanup(lambda: os.environ.pop("EDITBAY_RECORDS") if before is None else os.environ.update(EDITBAY_RECORDS=before))
        records.add(self.job, "check", sha256=sha256(self.video), verdict="FAIL")
        self.assertEqual("block", self.stop()["decision"])
        self.session = "s2"
        records.add(self.job, "check", sha256=sha256(self.video), verdict="PASS")
        self.assertIsNone(self.stop())

    def test_other_folders_older_files_and_running_work_are_left_alone(self):
        self.video.write_bytes(b"one")
        self.assertIsNone(self.stop(background_tasks=[{"id": "1", "command": "editbay go ."}]))
        share = self.job / "deliver" / "share" / "charts.preview-30mb.mp4"
        share.parent.mkdir()
        self.video.rename(share)
        self.assertIsNone(self.stop())                  # share.py's smaller copy
        share.rename(self.video)
        self.starts(60)
        self.assertIsNone(self.stop())                  # it was there before this session
        self.starts(-60)
        (self.job / "request.md").unlink()
        self.assertIsNone(self.stop())                  # a folder that is no video project

    def test_a_server_in_the_background_is_not_a_check(self):
        self.video.write_bytes(b"one")
        os.utime(self.video, (1_000_000_000, 1_000_000_000))   # and the copy kept the time of its source
        self.assertEqual("block", self.stop(background_tasks=[{"id": "1", "command": "npx review-page serve review"}])["decision"])

    def test_a_project_the_session_worked_in_counts_from_any_folder(self):
        (self.job / "EDIT.md").write_text("# EDIT: Charts\n", encoding="utf-8")
        self.video.write_bytes(b"one")
        elsewhere = self.dir / "elsewhere"
        elsewhere.mkdir()
        self.assertIsNone(self.stop(cwd=elsewhere))
        subprocess.run([sys.executable, str(TOOLS / "editbay.py"), "log", str(self.job)], env={**self.env, "CLAUDE_CODE_SESSION_ID": self.session}, check=True)
        self.assertIn(str(self.job), self.stop(cwd=elsewhere)["reason"])

    def test_the_plugin_runs_it(self):
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["Stop"]
        self.assertIn("tools/stop_check.py", hooks[0]["hooks"][0]["command"])


if __name__ == "__main__":
    unittest.main()
