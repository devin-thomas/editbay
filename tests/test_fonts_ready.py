"""fonts_ready.js: a web capture waits for its fonts and fails when a page draws in a fallback face.

Run from the editbay root: python3 -m unittest tests.test_fonts_ready -v
Needs Node; the document is a stand-in, so no browser.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/broll-sourcing/assets/fonts_ready.js"
NODE = shutil.which("node")

# faces: {family: status once document.fonts.ready resolves}; installed: families the machine can draw
STUB = """
const fontsReady = require(process.argv[1]);
const page = JSON.parse(process.argv[2]);
let ready = false;
const faces = Object.entries(page.faces).map(([family, status]) => ({family, get status() { return ready ? status : 'loading'; }}));
const texts = page.used.map(font => ({font, childNodes: [{nodeType: 3, textContent: 'Heading'}], getClientRects: () => [1]}));
const context = {font: '', measureText() {
  const [, name, base] = /72px (?:"([^"]+)", )?(\\S+)$/.exec(this.font);
  const generic = {monospace: 600, serif: 500, 'sans-serif': 550};
  return {width: name && page.installed.includes(name) ? 700 : generic[base]};
}};
global.document = {
  fonts: {get ready() { return Promise.resolve().then(() => { ready = true; }); }, [Symbol.iterator]: () => faces[Symbol.iterator]()},
  querySelectorAll: () => texts,
  createElement: () => ({getContext: () => context}),
};
global.getComputedStyle = el => ({fontFamily: el.font});
fontsReady().then(r => console.log(JSON.stringify(r)));
"""


@unittest.skipUnless(NODE, "Node is not on PATH")
class FontsReadyTests(unittest.TestCase):
    def run_page(self, faces, used, installed=()):
        page = {"faces": faces, "used": list(used), "installed": list(installed)}
        r = subprocess.run([NODE, "-e", STUB, str(SCRIPT), json.dumps(page)], capture_output=True, text=True,
                           encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_a_loaded_web_font_and_an_installed_font_pass(self):
        r = self.run_page({'"Inter"': "loaded"}, ["Inter, sans-serif", '"Arial", serif', "monospace"], ["arial"])
        self.assertEqual((r["ok"], r["fallback"]), (True, []))

    def test_a_web_font_that_failed_to_load_fails(self):
        r = self.run_page({"Inter": "error"}, ["Inter, sans-serif"])
        self.assertEqual((r["ok"], r["fallback"]), (False, ["inter"]))

    def test_a_family_nothing_declares_or_installs_fails(self):
        r = self.run_page({}, ["'Brand Sans', sans-serif"])
        self.assertEqual((r["ok"], r["fallback"]), (False, ["brand sans"]))


if __name__ == "__main__":
    unittest.main()
