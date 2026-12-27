"""The review page through @uppercut-labs/review-page. Needs uv and npx. A packed .tgz in work/review-page/, or
EDITBAY_REVIEW_PAGE_PACKAGE, is the package under test; without one the tool takes what npm has (1.3.0 until 1.5.0 is
out), and the cases expect that page."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from media_delivery import ROOT, TOOLS, bursts, clip, ffmpeg

TOOL = ["uv", "run", "-q", str(TOOLS / "review_page.py")]
PACKED = sorted((ROOT / "work" / "review-page").glob("*.tgz"))
ENV = {**os.environ, **({"EDITBAY_REVIEW_PAGE_PACKAGE": str(PACKED[-1])}
                        if PACKED and "EDITBAY_REVIEW_PAGE_PACKAGE" not in os.environ else {})}


def page(*args, env=None):
    return subprocess.run([*TOOL, *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=env or ENV)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def keys(value):
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    return {k for v in value for k in keys(v)} if isinstance(value, list) else set()


def newer():
    """Whether the package under test has versions, drawings and replies (1.5.0)."""
    spec = ENV.get("EDITBAY_REVIEW_PAGE_PACKAGE")
    if spec:
        return "1.3.0" not in spec
    try:
        urllib.request.urlopen("https://registry.npmjs.org/@uppercut-labs%2freview-page/1.5.0", timeout=10).close()
        return True
    except OSError:
        return False


NEW = newer()


def cut(item):
    """The file under review: the last version on 1.5.0, the item itself on 1.3.0."""
    return item["versions"][-1] if NEW else item


@unittest.skipUnless(shutil.which("uv") and shutil.which("npx"), "needs uv and npx")
class ReviewPage(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.deliver = self.dir / "deliver"
        self.deliver.mkdir()
        self.review = self.dir / "review"
        clip(self.deliver / "demo-master.mp4", size="160x90", faststart=False)
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=160x90:rate=30:duration=1", "-c:v", "prores_ks", "-profile:v", "0",
               self.deliver / "demo-overlay.mov")
        (self.deliver / "demo.en.srt").write_text("1\n00:00:00,100 --> 00:00:00,600\nhello <there>\n\n", encoding="utf-8")
        (self.deliver / "manifest.json").write_text(json.dumps([
            {"variant": "master", "file": "demo-master.mp4"}, {"variant": "overlay", "file": "demo-overlay.mov"},
            {"variant": "captions", "file": "demo.en.srt"}]), encoding="utf-8")
        cut = self.dir / "cut"
        cut.mkdir()
        (cut / "edl.json").write_text(json.dumps({"keep": [{"in": 0, "out": 2.0}, {"in": 5.0, "out": 8.0}],
                                                  "remove": [{"in": 2.0, "out": 5.0, "reason": "retake",
                                                              "text": "let me start over"},
                                                             {"in": 2.0, "out": 2.6, "reason": "dead air", "text": ""}]}), encoding="utf-8")

    def build(self, *args):
        r = page("build", self.deliver, "--title", "Demo", *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return load((self.dir if "--out" in args else self.review) / "review.json")

    def send(self, body):
        """Serve the page, press Send with this body, and wait for serve to write notes.json."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = subprocess.Popen([*TOOL, "serve", str(self.review), "--port", str(port)], stdout=subprocess.DEVNULL, env=ENV)
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{port}/api/answers", json.dumps(body).encode(),
                                             {"Content-Type": "application/json"})
            for _ in range(300):
                try:
                    with urllib.request.urlopen(request, timeout=10) as reply:
                        self.assertEqual(reply.status, 200)
                    break
                except urllib.error.HTTPError as error:
                    self.fail(error.read().decode())
                except urllib.error.URLError:
                    time.sleep(0.3)
            for _ in range(200):
                if (self.review / "notes.json").exists() and load(self.review / "notes.json"):
                    break
                time.sleep(0.2)
        finally:
            proc.terminate()
            proc.wait()
        return {n["id"]: n for n in load(self.review / "notes.json")}

    def test_every_deliverable_is_an_item_that_plays_on_a_phone(self):
        manifest = self.build()
        items = {i["id"]: i for i in manifest["items"]}
        self.assertEqual(list(items), ["master", "overlay", "captions"])
        self.assertEqual({i["verdict"] for i in items.values()}, {False})
        master = cut(items["master"])
        if NEW:
            self.assertEqual((master["id"], master["fps"]), ("v1", 30))
            self.assertEqual(master["transcript"], [{"at": 0.1, "text": "hello <there>"}])
        else:
            self.assertFalse({"versions", "replies", "fps", "transcript"} & keys(manifest))
        self.assertTrue((self.review / master["poster"]).exists())
        raw = (self.review / master["src"]).read_bytes()
        self.assertLess(raw.index(b"moov"), raw.index(b"mdat"), "the index is at the front, so seeking works")
        self.assertIn("playsinline", (self.review / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(items["overlay"]["status"], "This is a preview, not the master.")
        self.assertTrue(cut(items["overlay"])["src"].endswith(".mp4"))
        self.assertTrue(items["overlay"]["downloads"][0]["src"].endswith(".mov"))

    def test_questions_cover_captions_and_removals_with_nothing_filled_in(self):
        manifest = self.build()
        self.assertNotIn("default", keys(manifest))
        questions = {q["id"]: q for q in manifest["questions"]}
        self.assertEqual(questions["captions-hide"]["options"][0]["value"], "cap-100")
        self.assertIn("hello <there>", questions["cap-100-said"]["prompt"])
        self.assertIn("0:02.0  let me start over", questions["cuts"]["options"][0]["label"])

    def test_what_is_sent_becomes_notes_and_the_next_round_shows_both_cuts(self):
        first = cut(self.build()["items"][0])
        first_bytes = (self.review / first["src"]).read_bytes()
        answers = {"captions-hide": [], "cuts": ["cut-2000"], "cap-100-said": "Hello there.", "cap-100-shown": ""}
        if NEW:
            body = {"versions": {"master": "v1", "overlay": "v1"}, "notes": {"master": "nice colour"}, "answers": answers,
                    "itemComments": {"master": [{"id": "c1", "text": "too loud", "at": 0.4, "shapes": [
                        {"kind": "box", "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3}]}]}}
        else:
            body = {"notes": {"master": "0:00.4 too loud\nnice colour"}, "answers": answers}
        notes = self.send(body)
        by_words = {n["words"]: n for n in notes.values()}
        loud = by_words["too loud"]
        self.assertEqual((loud["target"], loud["version"], loud["time"], loud["state"], loud["evidence"], loud["round"]),
                         ("demo-master.mp4", "v1", 0.4, "open", "", 1))
        if NEW:
            self.assertEqual((loud["id"], loud["frame"], loud["said"]), ("c1", 12, "hello <there>"))
            self.assertTrue((self.review / loud["still"]).exists())
        self.assertIsNone(by_words["nice colour"]["time"])
        self.assertEqual(by_words["Put this back"]["target"], "cut:1")
        saved = load(self.review / "captions.json")[0]
        self.assertEqual((saved["corrected"], saved["on_screen"]), ("Hello there.", "Hello there."))

        loud.update(state="done", evidence="Lowered it 3 dB.")
        by_words["nice colour"]["question"] = "Warmer or cooler?"
        (self.review / "notes.json").write_text(json.dumps(list(notes.values())), encoding="utf-8")
        bursts(self.deliver / "demo-master.mp4", seconds=2, volume_db=0, size="160x90")
        items = {i["id"]: i for i in self.build()["items"]}
        if NEW:
            self.assertEqual([v["id"] for v in items["master"]["versions"]], ["v1", "v2"])
            self.assertEqual([v["id"] for v in items["overlay"]["versions"]], ["v1"], "an unchanged file has no new version")
            earlier = items["master"]["versions"][0]
            replies = {r["to"]: r for r in items["master"]["replies"]}
            self.assertEqual(replies["c1"], {"to": "c1", "status": "done", "text": "Lowered it 3 dB.", "at": 0.4})
            self.assertEqual(replies["note:v1"], {"to": "note:v1", "status": "question", "text": "Warmer or cooler?"})
        else:
            self.assertEqual(list(items), ["master", "master-earlier", "overlay", "captions"])
            earlier = items["master-earlier"]
            self.assertFalse((self.review / "answers.json").exists(), "the new round's boxes start empty")
        self.assertEqual((self.review / earlier["src"]).read_bytes(), first_bytes)
        self.assertEqual(page("notes", self.review).returncode, 0)
        kept = load(self.review / "notes.json")
        self.assertEqual(sorted((n["words"], n["state"], n["round"]) for n in kept),
                         [("Put this back", "open", 1), ("nice colour", "open", 1), ("too loud", "done", 1)],
                         "a rebuild adds nothing the reviewer did not send again")

    def test_titled_thumbnails_ask_which_to_test(self):
        for name in ("a.jpg", "b.jpg"):
            ffmpeg("-f", "lavfi", "-i", "color=navy:size=160x90", "-frames:v", "1", self.deliver / name)
        (self.deliver / "demo.en.srt").unlink()
        (self.deliver / "manifest.json").write_text(json.dumps([
            {"variant": "a", "file": "a.jpg", "title": "Say it once"}, {"variant": "b", "file": "b.jpg", "title": "Stop repeating"}]),
            encoding="utf-8")
        manifest = self.build()
        picks = next(q for q in manifest["questions"] if q["id"] == "picks")
        self.assertEqual([o["label"] for o in picks["options"]], ["Say it once", "Stop repeating"])
        self.assertNotIn("default", keys(manifest))

    def test_a_running_job_shows_its_progress_on_a_live_page(self):
        manifest = self.build("--now", "I'm rendering the vertical cut.", "--progress", "0.4")
        if NEW:
            self.assertTrue(manifest["live"])
            self.assertEqual((manifest["items"][0]["kind"], manifest["items"][0]["progress"]), ("note", 0.4))
        else:
            self.assertIn("I'm rendering the vertical cut.", manifest["summary"])
            self.assertEqual([i["id"] for i in manifest["items"]], ["master", "overlay", "captions"])

    def test_building_into_a_folder_with_its_own_media_leaves_those_files(self):
        own = self.dir / "media"
        own.mkdir()
        (own / "source.mp4").write_bytes(b"the only copy of a source")
        master = (self.deliver / "demo-master.mp4").read_bytes()
        self.build("--out", self.dir)
        self.build("--out", self.dir)
        self.assertEqual((own / "source.mp4").read_bytes(), b"the only copy of a source")
        self.assertEqual((self.deliver / "demo-master.mp4").read_bytes(), master)

    def test_check_fails_on_a_page_whose_media_is_gone_or_short_of_items(self):
        master = cut(self.build()["items"][0])
        self.assertEqual(page("check", self.review).returncode, 0)
        (self.review / master["src"]).unlink()
        r = page("check", self.review)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("404", r.stdout)
        manifest = load(self.deliver / "manifest.json")
        (self.deliver / "manifest.json").write_text(json.dumps(manifest + [{"variant": "extra", "file": "x.mp4"}]),
                                                    encoding="utf-8")
        r = page("check", self.review)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("3 items, the manifest has 4", r.stdout)

    def test_a_version_npm_does_not_have_prints_how_to_pack_it(self):
        r = page("build", self.deliver, env={**os.environ, "EDITBAY_REVIEW_PAGE_PACKAGE": "@uppercut-labs/review-page@9.9.9"})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("npm pack -w @uppercut-labs/review-page", r.stderr)
        self.assertIn("EDITBAY_REVIEW_PAGE_PACKAGE", r.stderr)


if __name__ == "__main__":
    unittest.main()
