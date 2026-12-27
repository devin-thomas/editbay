"""What hf.py reads from a project (files, hash, cues, editbay's rules), and what its command line sends to the CLI."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hf_fake import Bench, page  # noqa: E402
import hf_project  # noqa: E402
import hf_version  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.bench = Bench(folder.name)
        self.project = str(self.bench.project)

    def problems(self):
        return {(where, ref) for where, ref, _ in hf_project.referenced_files(self.project)[1]}

    def codes(self):
        return [f["code"] for f in hf_project.editbay_lint(self.project)["findings"]]


class FileTests(Case):
    def test_every_kind_of_reference_is_followed_to_a_file(self):
        self.bench.write(page(extra="""
            <link rel="stylesheet" href="css/look.css"><style>@font-face { src: url('fonts/body.woff2') }</style>
            <video src="clips/a.mp4#t=1" poster="stills/a.jpg"></video><div style="background: url(stills/b.jpg)"></div>
            <img srcset="stills/c.jpg 1x, stills/d.jpg 2x">
            <video data-color-grading='{"lut":{"src":"luts/film.cube"}}'></video>
            <div data-composition-src="compositions/card.html"></div>"""))
        self.bench.write('.x { background: url("../stills/e.jpg") }', "css/look.css")
        self.bench.write('<template><img src="stills/f.jpg"></template>', "compositions/card.html")
        self.assertEqual({ref for _, ref in self.problems()},
                         {"fonts/body.woff2", "clips/a.mp4#t=1", "stills/a.jpg", "stills/b.jpg", "stills/c.jpg", "stills/d.jpg", "luts/film.cube",
                          "../stills/e.jpg", "stills/f.jpg"})

    def test_addresses_data_and_notes_are_not_files(self):
        self.bench.write(page(extra="""<script src="https://cdn.example/gsap.js"></script><img src="data:image/png;base64,AA==">
            <!-- <img src="old.png"> --><a href="notes.html">x</a><svg><use href="#mark"></use></svg>
            <script>const el = '<img src="made-later.png">';</script>"""))
        self.assertEqual(self.problems(), set())

    def test_a_page_nothing_mounts_is_left_alone(self):
        self.bench.write('<img src="gone.png">', "compositions/draft.html")
        self.assertEqual(self.problems(), set())

    def test_other_capitals_are_reported(self):
        self.bench.write("x", "assets/Logo.png")
        self.bench.write(page(extra='<img src="assets/logo.png">'))
        self.assertEqual(self.problems(), {("index.html", "assets/logo.png")})

    def test_the_hash_follows_sources_and_ignores_renders_and_notes(self):
        self.bench.write("body {}", "../shared/look.css")
        self.bench.write(page(extra='<link rel="stylesheet" href="../shared/look.css">'))
        first = hf_project.project_hash(self.project)
        self.bench.write("frames", "renders/cut.mp4")
        self.bench.write("notes", "README.md")
        self.assertEqual(hf_project.project_hash(self.project), first)
        self.bench.write("body { color: red }", "../shared/look.css")
        self.assertNotEqual(hf_project.project_hash(self.project), first)


class CueTests(Case):
    def test_the_built_page_wins_over_the_beat_sheet(self):
        self.bench.write(json.dumps({"cues": [{"id": "a", "start": 1, "end": 2}, {"id": "b", "start": 6, "end": 7}]}), "../beats/beats.resolved.json")
        self.assertEqual(hf_project.cue_window(self.project, ["a"]), (0.5, 2.5))
        self.bench.write(page(extra='<div id="a" data-start="3.000000" data-duration="1.000000"></div>'))
        self.assertEqual(hf_project.cue_window(self.project, ["a"]), (2.5, 4.5))
        self.assertEqual(hf_project.cue_window(self.project, ["a", "b"], pad=0), (3, 7))

    def test_an_unknown_cue_lists_the_ones_there_are(self):
        self.bench.write(page(extra='<div id="card" data-start="3" data-duration="1"></div>'))
        with self.assertRaisesRegex(SystemExit, "Cues: .*card"):
            hf_project.cue_window(self.project, ["crad"])


class RuleTests(Case):
    def script(self, line):
        self.bench.write(page(extra=f"<script>const tl = gsap.timeline({{ paused: true }});\n{line}</script>"))
        return self.codes()

    def test_a_negative_position_fails(self):
        for line in ('tl.to(el, { x: 1, ease: "power2.out" }, -0.6);', "tl.fromTo('#a', {x: 0}, {x: fn(1, 2)}, -1);", "tl.add(child, -2)",
                     "tl.to('.a', {y: 2}, 0).to('.b', {y: 2}, - .5)"):
            self.assertEqual(self.script(line), ["negative-position"], line)

    def test_relative_and_ordinary_positions_pass(self):
        for line in ('tl.to(el, { x: -60 }, 0.6);', 'tl.to(el, { x: 1 }, "-=0.6");', "tl.fromTo(el, {x: -1}, {x: 0}, 2);", "tl.to(el, {x: -5});",
                     "gsap.set(el, { x: 1 }, -1);"):
            self.assertEqual(self.script(line), [], line)

    def test_a_missing_file_fails_the_check(self):
        self.bench.write(page(extra='<img src="gone.png">'))
        done = self.bench.hf("check", self.project, "--json")
        self.assertEqual(done.returncode, 1)
        self.assertEqual([f["code"] for f in json.loads(done.stdout)["editbay"]["findings"]], ["missing-asset"])

    def test_edges_off_the_frame_grid_still_fail(self):
        self.bench.write(page(fps=60, extra='<div id="x" data-start="94.967" data-duration="1.000000"></div>'))
        self.assertEqual(self.codes(), ["frame-grid"])


class CommandLineTests(Case):
    def test_sending_the_project_away_needs_approval(self):
        for command in (["share", "--public"], ["publish"], ["feedback", "--rating", "9", "--file-issue"]):
            done = self.bench.hf(*command)
            self.assertEqual(done.returncode, 1)
            self.assertIn("--allow-upload " + command[0], done.stderr)
        self.assertEqual(self.bench.runs(), [])
        self.assertEqual(self.bench.hf("--allow-upload", "share", "--public").returncode, 0)

    def test_every_command_carries_the_telemetry_opt_out(self):
        for command in (["check", self.project], ["feedback", "--rating", "9"], ["events", "--skill", "x"], ["snapshot", self.project, "-o", self.bench.folder / "s"]):
            self.bench.hf(*command)
        self.assertEqual({(r["env"]["HYPERFRAMES_NO_TELEMETRY"], r["env"]["DO_NOT_TRACK"]) for r in self.bench.runs()}, {("1", "1")})
        self.assertEqual(self.bench.runs()[-1]["args"][-2:], ["--describe", "false"])

    def test_an_old_node_is_named_before_the_cli_starts(self):
        with mock.patch.object(hf_version, "MIN_NODE", (99, 0)):
            done = self.bench.hf("check", self.project)
        self.assertEqual(done.returncode, 1)
        self.assertIn("needs Node 99.0", done.stderr)
        self.assertEqual(self.bench.runs(), [])

    def test_a_4k_window_is_estimated_by_its_own_length(self):
        done = self.bench.hf("render", self.project, "-o", self.bench.out, "--resolution", "landscape-4k", "--window", "0:0.5")
        self.assertIn("0.5s @ 10 fps = 5 frames", done.stderr)


@unittest.skipUnless(os.name == "posix", "signals")
class CheckTimeoutTests(Case):
    def test_a_hung_check_reports_pending(self):
        cli = self.bench.folder / "bin" / "npx_fake.py"
        cli.write_text("import time; print('layout pass', flush=True); time.sleep(30)", encoding="utf-8")
        done = self.bench.hf("check", self.project, "--json", "--check-timeout", "1")
        self.assertEqual(done.returncode, 124)
        self.assertEqual(json.loads(done.stdout)["status"], "PENDING")

    def test_a_slow_check_that_keeps_reporting_runs_to_its_end(self):
        cli = self.bench.folder / "bin" / "npx_fake.py"
        cli.write_text("import sys, time\nfor i in range(6): print('layout', i, file=sys.stderr, flush=True); time.sleep(0.5)\nprint('{\"ok\": true}')", encoding="utf-8")
        done = self.bench.hf("check", self.project, "--json", "--check-timeout", "1.5")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)["ok"])
        self.assertEqual(done.stderr.count("layout"), 6)


if __name__ == "__main__":
    unittest.main()
