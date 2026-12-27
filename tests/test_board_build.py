"""board_build.py: name a scene's pieces, time them to spoken words, compose the build-up and catch a stale one.

Run from the editbay root: python3 -m unittest tests.test_board_build -v
Needs uv (Pillow comes from the tool's inline dependencies) and ffmpeg. The last test draws a real scene with
Excalidraw; it needs Node, a Chromium-family browser and network.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ffpin import FFMPEG  # noqa: E402

TOOL = ROOT / "tools/board_build.py"
UV = shutil.which("uv")


def tool(*args):
    head = [UV, "run", "--quiet", str(TOOL)] if UV else [sys.executable, str(TOOL)]
    return subprocess.run([*head, *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")


def element(ident, kind, x, y, **more):
    return {"id": ident, "type": kind, "x": x, "y": y, "width": 100, "height": 40, "strokeColor": "#1e1e1e",
            "backgroundColor": "transparent", "groupIds": [], **more}


def scene(path, backdrop=True):
    els = [element("bg", "rectangle", 0, 0, width=320, height=180, backgroundColor="#101014", fillStyle="solid")]
    els += [element("a", "rectangle", 20, 20, backgroundColor="#e03131", fillStyle="solid"),
            element("b", "rectangle", 150, 20, backgroundColor="#2f9e44", fillStyle="solid"),
            element("c", "text", 20, 100, text="upload", originalText="upload", fontSize=28, fontFamily=1)]
    path.write_text(json.dumps({"type": "excalidraw", "version": 2, "elements": els if backdrop else els[1:],
                                "appState": {"viewBackgroundColor": "#101014"}}), encoding="utf-8")


SPEC = {"slug": "flow", "length": 3, "fps": 30, "steps": [
    {"name": "input", "elements": [1], "word": "upload"},
    {"name": "output", "elements": [2], "word": "the result", "effect": "wipe-right"},
    {"name": "label", "elements": [3], "word": "done", "effect": "wipe-up"}]}


def picture(path, boxes, background="black@0.0"):
    """A 320x180 PNG with the given (x, y, colour) boxes, transparent unless a background is given."""
    draw = "".join(f",drawbox=x={x}:y={y}:w=100:h=40:color={c}:t=fill:replace=1" for x, y, c in boxes)
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180",
                    "-vf", f"format=rgba,drawbox=w=iw:h=ih:color={background}:t=fill:replace=1{draw}",
                    "-frames:v", "1", str(path)], check=True)


class StepsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = d = Path(self.tmp.name)
        scene(d / "flow.excalidraw")
        (d / "spec.json").write_text(json.dumps(SPEC), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def board(self):
        return json.loads((self.dir / "out/flow.steps.json").read_text(encoding="utf-8"))

    def make(self, spec=None, source="flow.excalidraw"):
        if spec:
            (self.dir / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        return tool("steps", self.dir / source, self.dir / "spec.json", self.dir / "out")

    def test_an_element_in_no_step_stops_the_run_and_is_named(self):
        r = self.make({**SPEC, "steps": SPEC["steps"][:2]})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("element 3 (text 'upload' at 20,100)", r.stdout)
        self.assertFalse((self.dir / "out/flow.steps.json").exists())

    def test_redrawing_keeps_a_retime_and_a_scene_without_a_backdrop_gets_one(self):
        self.assertEqual(self.make().returncode, 0)
        board = self.board()
        board["steps"][1]["at"] = 1.75
        (self.dir / "out/flow.steps.json").write_text(json.dumps(board), encoding="utf-8")
        self.assertEqual(self.make().returncode, 0)
        self.assertEqual(self.board()["steps"][1]["at"], 1.75)
        scene(self.dir / "bare.excalidraw", backdrop=False)
        spec = {**SPEC, "slug": "bare", "steps": [{"name": "all", "elements": [0, 1, 2]}]}
        r = self.make(spec, source="bare.excalidraw")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads((self.dir / "out/bare.excalidraw").read_text(encoding="utf-8"))
        self.assertEqual([e["id"] for e in out["elements"]], ["bare-0", "bare-1", "bare-2", "bare-3"])

    def test_each_piece_lands_on_its_spoken_word(self):
        self.assertEqual(self.make().returncode, 0)
        words = [{"text": t, "start": s, "end": s + 0.3} for t, s in
                 (("First,", 0.1), ("upload.", 0.8), ("Then", 1.4), ("the", 1.9), ("result,", 2.1), ("done.", 3.0))]
        (self.dir / "words.json").write_text(json.dumps(words), encoding="utf-8")
        r = tool("retime", self.dir / "out/flow.steps.json", self.dir / "words.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([s["at"] for s in self.board()["steps"]], [0.8, 1.9, 3.0])
        self.assertEqual(self.board()["length"], 4.5)
        (self.dir / "words.json").write_text(json.dumps(words[:-1]), encoding="utf-8")
        r = tool("retime", self.dir / "out/flow.steps.json", self.dir / "words.json")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("'done' is not said", r.stdout)

    def test_export_names_an_uncovered_element_before_it_installs_anything(self):
        self.assertEqual(self.make().returncode, 0)
        board = self.board()
        board["steps"] = board["steps"][:2]
        (self.dir / "out/flow.steps.json").write_text(json.dumps(board), encoding="utf-8")
        r = tool("export", self.dir / "out/flow.steps.json", "--out", self.dir / "layers", "--work", self.dir / "work")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("elements in no step: 3", r.stdout)
        self.assertFalse((self.dir / "work").exists())


class ComposeTests(unittest.TestCase):
    BOXES = [(20, 20, "0xe03131"), (150, 20, "0x2f9e44"), (20, 100, "0xffffff")]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = d = Path(self.tmp.name)
        self.layers = d / "layers/flow"
        self.layers.mkdir(parents=True)
        for i, box in enumerate(self.BOXES):
            picture(self.layers / f"{i + 1:02}.png", [box])
        picture(d / "layers/flow.png", self.BOXES, background="0x101014")
        board = {"fps": 30, "length": 2, "steps": [
            {"name": n, "elements": [i + 1], "effect": e, "for": 0.3, "at": 0.2 + 0.4 * i}
            for i, (n, e) in enumerate((("a", "fade"), ("b", "wipe-right"), ("c", "wipe-up")))]}
        (d / "flow.steps.json").write_text(json.dumps(board), encoding="utf-8")
        (self.layers / "steps.json").write_text(
            json.dumps({**board, "size": [320, 180], "background": "#101014"}), encoding="utf-8")
        self.files = (d / "flow.steps.json", self.layers)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_changed_piece_fails_verify_until_the_video_is_composed_again(self):
        video = self.dir / "flow-build.mp4"
        for command in (("compose", *self.files, video), ("verify", *self.files, video)):
            r = tool(*command)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        picture(self.layers / "03.png", [(24, 100, "0xffffff")])  # one element moved by 4 px
        r = tool("verify", *self.files, video)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("stale", r.stdout)
        picture(self.dir / "layers/flow.png", [*self.BOXES[:2], (24, 100, "0xffffff")], background="0x101014")
        for command in (("compose", *self.files, video), ("verify", *self.files, video)):
            r = tool(*command)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_video_that_ends_on_another_picture_fails(self):
        video = self.dir / "flow-build.mp4"
        self.assertEqual(tool("compose", *self.files, video).returncode, 0)
        picture(self.dir / "layers/flow.png", self.BOXES[:2], background="0x101014")
        r = tool("verify", *self.files, video)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("differs from the finished still", r.stdout)


@unittest.skipUnless(shutil.which("npx"), "needs Node: it draws with Excalidraw")
class ExportTests(unittest.TestCase):
    def test_a_real_scene_exports_composes_and_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            scene(d / "flow.excalidraw")
            (d / "spec.json").write_text(json.dumps(SPEC), encoding="utf-8")
            steps = d / "out/flow.steps.json"
            for command in (("steps", d / "flow.excalidraw", d / "spec.json", d / "out"),
                            ("export", steps, "--out", d / "layers"),
                            ("compose", steps, d / "layers/flow", d / "flow.mp4"),
                            ("verify", steps, d / "layers/flow", d / "flow.mp4")):
                r = tool(*command)
                self.assertEqual(r.returncode, 0, f"{command[0]}: {r.stdout}{r.stderr}")
            self.assertEqual(len(list((d / "layers/flow").glob("*.png"))), 3)

    def test_whole_scenes_are_drawn_after_an_install_that_was_cut_off(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            d = Path(tmp)
            scene(d / "flow.excalidraw")
            (d / "work/node_modules/@excalidraw/excalidraw").mkdir(parents=True)     # what a stopped npm leaves
            r = tool("render", d / "flow.excalidraw", "--out", d / "drawn", "--work", d / "work")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("installing", r.stdout)
            size = lambda f: tuple(int.from_bytes(f.read_bytes()[n:n + 4], "big") for n in (16, 20))
            self.assertEqual(size(d / "drawn/flow.png"), (640, 360))
            r = tool("render", d / "flow.excalidraw", "--out", d / "drawn", "--svg", "--work", d / "work")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("installing", r.stdout)
            self.assertIn("<svg", (d / "drawn/flow.svg").read_text(encoding="utf-8")[:200])


@unittest.skipIf(os.name == "nt", "the stand-in npm and node are shell scripts")
class InstallTests(unittest.TestCase):
    def test_a_failed_install_leaves_nothing_and_the_next_run_finishes_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            scene(d / "flow.excalidraw")
            (d / "bin").mkdir()

            def stand_in(name, body):
                (d / "bin" / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
                (d / "bin" / name).chmod(0o755)

            def render():
                return subprocess.run([sys.executable, str(TOOL), "render", str(d / "flow.excalidraw"), "--out", str(d / "drawn"), "--work", str(d / "work")],
                                      capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PATH": f"{d / 'bin'}{os.pathsep}{os.environ['PATH']}"})

            stand_in("node", "exit 0")
            stand_in("npm", "mkdir -p node_modules/@excalidraw; exit 1")
            r = render()
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("npm install failed", r.stdout)
            self.assertEqual([p.name for p in (d / "work").iterdir() if p.is_dir()], [])
            stand_in("npm", "mkdir -p node_modules/@excalidraw; echo {} > node_modules/.package-lock.json")
            self.assertEqual(render().returncode, 0)
            stand_in("npm", "exit 9")
            self.assertEqual(render().returncode, 0)      # finished: npm is not asked again
            (d / "work/node_modules/.editbay-installed").write_text("another package.json", encoding="utf-8")
            self.assertEqual(render().returncode, 1)      # the packages changed: asked again


if __name__ == "__main__":
    unittest.main()
