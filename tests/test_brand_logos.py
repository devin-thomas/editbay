"""Logos on the word, on boards and in diagrams (tools/brand_logos.py)."""
import json, re, subprocess, sys, tempfile, unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import brand_logos as bl, safe_zone

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 12"><path fill="{}" d="M0 0h24v12H0z"/></svg>'
REGISTRY = {"brands": [{"id": "acme", "name": "Acme", "aliases": ["acme"], "logo": "acme.svg"},
                       {"id": "bolt", "name": "Bolt Studio", "aliases": ["bolt studio"], "logo": "bolt.svg"},
                       {"id": "go", "name": "Go", "aliases": ["go", "golang"], "common_aliases": ["go"], "logo": "go.svg"}]}


class LogoCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.write("brands.json", REGISTRY)
        (self.dir / "logos" / "mono").mkdir(parents=True)
        for name, colour in (("acme", "#d02030"), ("bolt", "#101010"), ("zeta", "#2030d0"), ("mono/bolt-white", "#ffffff")):
            (self.dir / "logos" / f"{name}.svg").write_text(SVG.format(colour), encoding="utf-8")

    def write(self, name, data):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    def run_tool(self, *args):
        r = subprocess.run([sys.executable, str(TOOLS / "brand_logos.py"), "--brands", str(self.dir / "brands.json"), "--library", str(self.dir / "logos"),
                            *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertNotIn("Traceback", r.stderr)
        self.out = r.stdout + r.stderr
        return r.returncode

    def words(self, text):
        return self.write("words.json", [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate(text.split())])

    def test_a_project_brand_pops_and_lands_in_a_diagram_without_a_registry_edit(self):
        extra = self.write("extra.json", {"brands": [{"id": "zeta", "name": "Zeta", "aliases": ["zeta"], "logo": "zeta.svg"}, {"id": "acme", "aliases": ["ack me"]}]})
        words = self.words("then ack me and zeta answered")
        self.assertEqual(self.run_tool("--words", words, "--project", self.dir / "hf", "--extra", extra, "--shown", "0-9=none"), 0, self.out)
        page = (self.dir / "hf/compositions/logos.html").read_text(encoding="utf-8")
        self.assertIn('alt="Acme"', page)
        self.assertIn('alt="Zeta"', page)
        text = {"id": "t1", "type": "text", "text": "Zeta runs it", "x": 100, "y": 100, "width": 200, "height": 50, "fontSize": 40}
        scene = self.write("b.excalidraw", {"appState": {"viewBackgroundColor": "#000000"}, "elements": [text]})
        self.assertEqual(self.run_tool("--scene", scene, "--extra", extra), 0, self.out)
        first = scene.read_text(encoding="utf-8")
        image, moved = json.loads(first)["elements"]
        self.assertEqual((image["type"], image["customData"]["logoFor"]), ("image", "t1"))
        self.assertGreater(moved["x"], image["x"] + image["width"])
        self.assertAlmostEqual(image["width"] / image["height"], 2.0)
        self.run_tool("--scene", scene, "--extra", extra)
        self.assertEqual(scene.read_text(encoding="utf-8"), first)  # a second run adds nothing

    def test_an_ordinary_word_on_a_board_gets_no_logo_until_it_is_allowed(self):
        (self.dir / "logos" / "go.svg").write_text(SVG.format("#00a0d0"), encoding="utf-8")
        labels = ("Go left", "Acme", "Bolt Studio")
        board = {"elements": [{"id": f"t{i}", "type": "text", "text": label, "x": 100, "y": 100 * i, "width": 200, "height": 50, "fontSize": 40}
                              for i, label in enumerate(labels)]}
        marked = lambda path: {e["customData"]["logoFor"] for e in json.loads(path.read_text(encoding="utf-8"))["elements"] if e["type"] == "image"}
        scene = self.write("board.excalidraw", board)
        self.assertEqual(self.run_tool("--scene", scene), 0, self.out)
        self.assertEqual(marked(scene), {"t1", "t2"})
        self.assertRegex(self.out, r"Go left: where it means the brand, add --allow go")
        self.assertEqual(self.run_tool("--scene", scene, "--allow", "go"), 0, self.out)
        self.assertEqual(marked(scene), {"t0", "t1", "t2"})
        only = self.write("only.excalidraw", board)
        self.assertEqual(self.run_tool("--scene", only, "--only", "acme"), 0, self.out)
        self.assertEqual(marked(only), {"t1"})

    def test_a_black_mark_uses_its_white_version_on_a_dark_board(self):
        import base64
        text = {"id": "t", "type": "text", "text": "Bolt Studio", "x": 0, "y": 0, "width": 200, "height": 50, "fontSize": 40}
        for ground, colour in (("#0a0a0a", b"#ffffff"), ("#ffffff", b"#101010")):
            scene = {"appState": {"viewBackgroundColor": ground}, "elements": [dict(text)]}
            bl.add_to_scene(scene, REGISTRY["brands"], [self.dir / "logos"])
            self.assertIn(colour, base64.b64decode(next(iter(scene["files"].values()))["dataURL"].split(",")[1]))

    def test_a_name_on_a_board_without_its_logo_is_listed(self):
        row = lambda mark: f'<div id="C1" data-start="0"><table><tr><td><img src="assets/logos/bolt.svg"></td><td>Bolt Studio</td></tr><tr>{mark}<td>Acme 2</td></tr></table></div>'
        caption = '<div id="cap0" class="cap-line"><span>Acme</span></div>'
        self.write("hf/index.html", row("") + caption)
        self.assertEqual(self.run_tool("--check-screen", self.dir / "hf"), 1)
        self.assertEqual(self.out.count("ERROR"), 1, self.out)
        self.assertIn('"Acme 2" names Acme with no logo beside it', self.out)
        self.write("hf/index.html", row('<td><img src="assets/logos/acme.svg"></td>') + "<p>ready, set, go</p>")
        self.assertEqual(self.run_tool("--check-screen", self.dir / "hf"), 0, self.out)

    def test_a_missing_composition_fails_and_says_how_to_build_it(self):
        (self.dir / "empty").mkdir()
        for folder in ("nowhere", "empty"):
            self.assertEqual(self.run_tool("--check-screen", self.dir / folder), 1, self.out)
            self.assertRegex(self.out, r"no composition at .*index\.html.*uv run \S*hf_scaffold\.py")

    def test_a_name_said_over_another_product_is_marked_and_a_slip_corrected(self):
        words = self.words("I asked acme to make a page")
        args = ("--words", words, "--project", self.dir / "hf", "--shown", "0-9=bolt")
        self.assertEqual(self.run_tool(*args, "--check"), 0, self.out)
        self.assertIn("Bolt Studio: said Acme; if that was a slip, add --slip 1.00=bolt", self.out)
        self.assertEqual(self.run_tool(*args, "--slip", "1.0=bolt"), 0, self.out)
        page = (self.dir / "hf/compositions/logos.html").read_text(encoding="utf-8")
        self.assertIn("On screen: Bolt Studio", page)
        self.assertNotIn("acme.svg", page)
        self.assertIn("| Bolt Studio | Bolt Studio |", (self.dir / "hf/LOGOS.md").read_text(encoding="utf-8"))

    def test_the_row_stays_in_the_safe_zone(self):
        self.run_tool("--words", self.words("acme then bolt studio"), "--project", self.dir / "hf")
        page = (self.dir / "hf/compositions/logos.html").read_text(encoding="utf-8")
        x, y, w, h = map(int, re.search(r"left: (\d+)px; top: (\d+)px; width: (\d+)px; height: (\d+)px", page).groups())
        self.assertEqual(safe_zone.load(1080, 1920).outside((x, y, x + w, y + h)), "")


if __name__ == "__main__":
    unittest.main()
