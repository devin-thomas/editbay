"""hf.py render, wait, refresh, repeat and stop, on this machine and on a render host.

The CLI, node and ssh are stand-ins (tests/hf_fake.py); ffmpeg, processes, locks and files are real.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hf_fake import TOOLS, Bench, page  # noqa: E402
from uppercut_subprocess_runner import kill_tree  # noqa: E402
import hf_project  # noqa: E402


def until(condition, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.bench = Bench(folder.name)

    def render(self, *args, out=None):
        return self.bench.hf("render", self.bench.project, "-o", out or self.bench.out, *args)

    def assertExit(self, done, code):
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)


class RenderTests(Case):
    def test_a_render_leaves_a_record_that_names_its_run_and_file(self):
        self.assertExit(self.render(), 0)
        r = self.bench.record()
        self.assertEqual((r["exit_code"], r["window"]), (0, None))
        self.assertEqual(r["output_sha256"], hf_project.file_hash(self.bench.out))
        self.assertEqual(r["project_hash"], hf_project.project_hash(str(self.bench.project), str(self.bench.out)))
        self.assertTrue(r["run_id"] and r["started"] and r["finished"])

    def test_the_cli_runs_quiet_strict_about_files_and_without_paid_keys(self):
        self.assertExit(self.render(), 0)
        run = self.bench.runs()[0]
        self.assertIn("--no-best-effort", run["args"])
        for name in ("CI", "HYPERFRAMES_NO_TELEMETRY", "DO_NOT_TRACK"):
            self.assertEqual(run["env"][name], "1")
        self.assertNotIn("GEMINI_API_KEY", run["env"])

    def test_temporary_frames_are_gone_after_a_render(self):
        self.assertExit(self.render(), 0)
        self.assertFalse(Path(self.bench.runs()[0]["env"]["TMPDIR"]).exists())

    def test_a_window_renders_only_its_own_frames(self):
        self.assertExit(self.render("--window", "0.52:1.4"), 0)
        run = self.bench.runs()[0]["args"]
        self.assertEqual(run[-4:], ["--start", "0.500000", "--end", "1.400000"])
        self.assertEqual(self.bench.record()["window"], [0.5, 1.4])

    def test_files_beside_the_project_are_let_in_only_when_a_page_names_them(self):
        self.assertExit(self.render(), 0)
        self.bench.write("body {}", "../shared/look.css")
        self.bench.write(page(extra='<link rel="stylesheet" href="../shared/look.css">'))
        self.assertExit(self.render(), 0)
        self.assertEqual(["--include-outside-files" in run["args"] for run in self.bench.runs()], [False, True])

    def test_a_cue_renders_its_span_with_padding(self):
        self.bench.write(page(duration="10.000000", extra='<div id="card" class="clip" data-start="4.000000" data-duration="2.000000"></div>'))
        self.assertExit(self.render("--cue", "card"), 0)
        self.assertEqual(self.bench.record()["window"], [3.5, 6.5])

    def test_a_missing_file_ends_the_render_before_the_first_frame(self):
        self.bench.write(page(extra='<img src="assets/card.png">'))
        done = self.render()
        self.assertExit(done, 1)
        self.assertIn("assets/card.png", done.stderr)
        self.assertEqual(self.bench.runs(), [])
        self.assertExit(self.bench.hf("wait", self.bench.out), 1)

    def test_a_failed_preflight_keeps_the_render_that_was_there(self):
        self.assertExit(self.render(), 0)
        self.bench.write(page(extra='<img src="gone.png">'))
        self.assertExit(self.render(), 1)
        self.assertTrue(self.bench.out.exists())

    def test_a_failed_render_leaves_no_output_under_its_name(self):
        self.assertExit(self.render(), 0)
        self.bench.control(exit=1)
        self.assertExit(self.render(), 1)
        self.assertFalse(self.bench.out.exists())
        self.assertTrue(self.bench.out.with_suffix(".previous.mp4").exists())

    def test_a_render_with_too_few_frames_fails(self):
        self.bench.control(short=4)
        done = self.render()
        self.assertExit(done, 1)
        self.assertIn("16 frames where the composition has 20", done.stderr)

    def test_full_renders_stop_at_the_budget_and_windows_do_not_count(self):
        (self.bench.folder / "edit" / "EDIT.md").write_text("- **Render budget.** 1 full render\n", encoding="utf-8")
        self.assertExit(self.render("--window", "0:1"), 0)
        self.assertExit(self.render("--quality", "draft"), 0)
        self.assertExit(self.render(), 0)
        fourth = self.render()
        self.assertExit(fourth, 1)
        self.assertIn("1 of 1 full renders", fourth.stderr)
        self.assertIn("--cue", fourth.stderr)
        self.assertExit(self.render("--window", "0:1"), 0)

    def test_the_brief_as_it_is_written_limits_full_renders(self):
        brief = self.bench.folder / "edit" / "EDIT.md"
        brief.with_name("request.md").write_text("Make a film.", encoding="utf-8")
        start = lambda command: subprocess.run([sys.executable, str(TOOLS / "edit_brief.py"), command, str(brief)],
                                               capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(start("start").returncode, 0)
        self.assertNotIn("budget", start("check").stdout.lower())
        for _ in range(3):
            self.assertExit(self.render(), 0)
        self.assertExit(self.render(), 1)


class WaitTests(Case):
    def test_wait_does_not_take_the_last_render_for_the_one_just_started(self):
        self.assertExit(self.render(), 0)
        first = self.bench.record()["run_id"]
        self.bench.write(page("blue"))
        self.bench.control(sleep=1.5)
        running = self.bench.start("render", self.bench.project, "-o", self.bench.out)
        self.assertExit(self.bench.hf("wait", self.bench.out), 0)
        second = self.bench.record()
        self.assertNotEqual(second["run_id"], first)
        self.assertEqual(second["project_hash"], hf_project.project_hash(str(self.bench.project), str(self.bench.out)))
        self.assertEqual(running.wait(20), 0)

    def test_wait_reports_a_render_that_was_killed(self):
        self.bench.control(sleep=30)
        running = self.bench.start("render", self.bench.project, "-o", self.bench.out)
        self.assertTrue(until(lambda: Path(f"{self.bench.log}.child").exists()))
        running.kill()
        running.wait(10)
        self.assertExit(self.bench.hf("wait", self.bench.out), 125)
        for pid in (int(Path(f"{self.bench.log}.child").read_text(encoding="utf-8")), self.bench.runs()[0]["pid"]):
            kill_tree(pid, grace=1)

    def test_wait_gives_the_exit_code_of_a_failed_render(self):
        self.bench.control(exit=1)
        self.render()
        self.assertExit(self.bench.hf("wait", self.bench.out), 1)

    def test_a_truncated_output_does_not_pass(self):
        import hf_render
        self.assertExit(self.render(), 0)
        self.assertEqual(hf_render.wait(str(self.bench.out), grace=0), 0)
        self.bench.out.write_bytes(self.bench.out.read_bytes()[:-200])
        self.assertEqual(hf_render.wait(str(self.bench.out), grace=0), 1)

    def test_wait_without_a_render_says_so(self):
        import hf_render
        self.assertEqual(hf_render.wait(str(self.bench.out), grace=0), 3)

    def test_stop_ends_the_browser_too(self):
        self.bench.control(sleep=30)
        running = self.bench.start("render", self.bench.project, "-o", self.bench.out)
        self.assertTrue(until(lambda: Path(f"{self.bench.log}.child").exists()))
        self.assertExit(self.bench.hf("stop", self.bench.out), 0)
        running.wait(10)
        self.assertEqual(self.bench.record()["exit_code"], 130)
        child = int(Path(f"{self.bench.log}.child").read_text(encoding="utf-8"))
        self.assertTrue(until(lambda: not alive(child), 5), "the browser is still running")


class RefreshTests(Case):
    def test_refresh_renders_again_only_when_something_changed(self):
        self.assertExit(self.render("--window", "0:1"), 0)
        self.assertExit(self.bench.hf("refresh", self.bench.out), 0)
        self.assertEqual(len(self.bench.runs()), 1)
        self.bench.write(page("green"))
        self.assertExit(self.bench.hf("refresh", self.bench.out), 0)
        self.assertEqual(len(self.bench.runs()), 2)
        self.assertEqual(self.bench.record()["window"], [0, 1])

    def test_refresh_replaces_a_truncated_file_and_one_from_another_version(self):
        self.assertExit(self.render(), 0)
        self.bench.out.write_bytes(self.bench.out.read_bytes()[:-200])
        self.assertExit(self.bench.hf("refresh", self.bench.out), 0)
        self.assertEqual(len(self.bench.runs()), 2)
        self.bench.env["EDITBAY_HF_VERSION"] = "0.10.70"
        self.assertExit(self.bench.hf("refresh", self.bench.out), 0)
        self.assertEqual(self.bench.record()["version"], "0.10.70")

    def test_repeat_counts_the_frames_that_differ(self):
        self.assertExit(self.render(), 0)
        self.assertExit(self.bench.hf("repeat", self.bench.out), 0)
        self.assertEqual(self.bench.record()["repeat"], {"frames": 20, "differing": []})
        self.assertFalse(self.bench.out.with_suffix(".repeat.mp4").exists())

    def test_repeat_names_the_frames_that_are_not_the_same_twice(self):
        self.bench.control(noise=True)
        self.assertExit(self.render(), 0)
        done = self.bench.hf("repeat", self.bench.out)
        self.assertExit(done, 1)
        first, last = self.bench.record()["repeat"]["differing"][0]
        self.assertTrue(first <= 5 and last >= 7, done.stdout)


class HostTests(Case):
    def test_a_host_render_comes_back_checked_and_leaves_no_run_behind(self):
        self.bench.write(page(extra='<img src="../shared/logo.png"><img src="assets/a b.png">'))
        self.bench.write("logo", "../shared/logo.png")
        self.bench.write("card", "assets/a b.png")
        done = self.render("--host", "studio", "--window", "0:1")
        self.assertExit(done, 0)
        r = self.bench.record()
        self.assertEqual((r["host"], r["exit_code"], r["window"]), ("studio", 0, [0, 1]))
        self.assertEqual(r["output_sha256"], hf_project.file_hash(self.bench.out))
        self.assertTrue(self.bench.runs()[0]["cwd"].startswith(str(self.bench.host_root.resolve())))
        self.assertEqual(list((self.bench.host_root / "runs").iterdir()), [])
        self.assertExit(self.bench.hf("wait", self.bench.out), 0)

    def test_a_second_host_render_copies_only_what_changed(self):
        self.assertExit(self.render("--host", "studio"), 0)
        self.bench.write(page("blue"))
        self.assertIn("copying 1 of", self.render("--host", "studio").stderr)

    def test_the_render_goes_on_when_the_connection_ends_and_wait_collects_it(self):
        self.bench.control(sleep=3)
        client = self.bench.start("render", self.bench.project, "--host", "studio", "-o", self.bench.out)
        self.assertTrue(until(lambda: Path(f"{self.bench.log}.child").exists()))
        self.assertTrue(until(lambda: self.bench.record().get("detached")))
        client.kill()
        client.wait(10)
        self.assertFalse(self.bench.out.exists())
        self.assertExit(self.bench.hf("wait", self.bench.out), 0)
        self.assertEqual(self.bench.record()["output_sha256"], hf_project.file_hash(self.bench.out))

    def test_a_damaged_copy_is_fetched_again(self):
        import hf_host
        import hf_render

        def damaged(entry, run_id, folder):
            hf_host.fetch_there(entry, run_id, folder)
            file = Path(folder) / "out" / self.bench.out.name
            file.write_bytes(file.read_bytes()[:-1])
        with mock.patch.object(hf_render, "fetch_there", damaged):
            self.assertExit(self.render("--host", "studio"), 255)
        self.assertFalse(self.bench.out.exists())
        self.assertExit(self.bench.hf("wait", self.bench.out), 0)
        self.assertEqual(self.bench.record()["output_sha256"], hf_project.file_hash(self.bench.out))

    def test_a_host_that_is_away_for_a_while_does_not_end_the_wait(self):
        import hf_host
        self.bench.control(sleep=2)
        client = self.bench.start("render", self.bench.project, "--host", "studio", "-o", self.bench.out)
        self.assertTrue(until(lambda: Path(f"{self.bench.log}.child").exists() and self.bench.record().get("detached")))
        client.kill()
        client.wait(10)
        self.bench.down.write_text("", encoding="utf-8")
        threading.Timer(1, self.bench.down.unlink).start()
        with mock.patch.object(hf_host, "RETRY", 0.2):
            waited = self.bench.hf("wait", self.bench.out)
        self.assertExit(waited, 0)
        self.assertIn("is not answering", waited.stderr)

    def test_a_failure_on_the_host_is_a_failure_here(self):
        self.bench.control(exit=1)
        self.assertExit(self.render("--host", "studio"), 1)
        self.assertExit(self.bench.hf("wait", self.bench.out), 1)

    def test_stop_reaches_the_host(self):
        self.bench.control(sleep=40)
        client = self.bench.start("render", self.bench.project, "--host", "studio", "-o", self.bench.out)
        self.assertTrue(until(lambda: Path(f"{self.bench.log}.child").exists()))
        self.assertTrue(until(lambda: self.bench.record().get("detached")))
        self.assertExit(self.bench.hf("stop", self.bench.out), 0)
        client.wait(20)
        self.assertNotEqual(self.bench.record()["exit_code"], 0)
        child = int(Path(f"{self.bench.log}.child").read_text(encoding="utf-8"))
        self.assertTrue(until(lambda: not alive(child), 5), "the browser is still running")

    def test_check_and_snapshot_run_on_the_host(self):
        done = self.bench.hf("check", self.bench.project, "--json", "--host", "studio")
        self.assertExit(done, 0)
        self.assertIn('"editbay"', done.stdout)
        shots = self.bench.folder / "shots"
        self.assertExit(self.bench.hf("snapshot", self.bench.project, "--at", "1", "-o", shots, "--host", "studio"), 0)
        self.assertEqual((shots / "frame-00.png").read_bytes(), b"png")

    def test_an_unknown_host_shows_how_to_add_it(self):
        done = self.render("--host", "nowhere")
        self.assertExit(done, 1)
        self.assertIn('"render_hosts"', done.stderr)


def alive(pid):
    if sys.platform == "win32":
        import subprocess
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
        return str(pid) in listing
    import os
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


if __name__ == "__main__":
    unittest.main()
