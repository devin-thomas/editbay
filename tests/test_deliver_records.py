import json
import shutil
import tempfile
import unittest
from pathlib import Path

from media_delivery import clip, ffmpeg, run, seed_report
import test_deliver
from test_deliver import sha


class DeliveryRecords(unittest.TestCase):
    setUp = test_deliver.Delivery.setUp
    deliver = test_deliver.Delivery.deliver
    manifest = test_deliver.Delivery.manifest

    def test_captions_keep_non_ascii_words(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        words = self.dir / "w.json"
        words.write_text(json.dumps([{"text": "café", "start": 0.1, "end": 0.6}], ensure_ascii=False), encoding="utf-8")
        seed_report(self.dir, src)
        r = run("deliver.py", "--out", self.out, "--slug", "demo", "--config", self.config,
                "--file", f"master={src}", "--words", words, env={"PYTHONUTF8": "0"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("café", (self.out / "demo.en.srt").read_text(encoding="utf-8"))

    def words(self, texts, step=0.3):
        path = self.dir / "words.json"
        path.write_text(json.dumps([{"text": t, "start": round(i * step, 2), "end": round(i * step + 0.25, 2)}
                                    for i, t in enumerate(texts)]), encoding="utf-8")
        return path

    def srt(self):
        blocks = (self.out / "demo.en.srt").read_text(encoding="utf-8").strip().split("\n\n")
        return [(b.split("\n")[1], b.split("\n")[2]) for b in blocks]

    def test_moving_a_caption_break_retimes_only_those_two_cues(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        words = self.words("one two three four five six".split())
        lines = self.dir / "captions.txt"
        lines.write_text("one two\nthree four\nfive six\n", encoding="utf-8")
        self.assertEqual(self.deliver("--file", f"master={src}", "--words", words, "--captions", lines).returncode, 0)
        before = self.srt()
        lines.write_text("one two three\nfour\nfive six\n", encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--words", words, "--captions", lines)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        after = self.srt()
        self.assertEqual(before[2], after[2])
        self.assertEqual(after[0], ("00:00:00,000 --> 00:00:00,850", "one two three"))
        self.assertEqual(after[1], ("00:00:00,900 --> 00:00:01,150", "four"))

    def test_saved_on_screen_text_from_the_review_page_is_the_caption(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        words = self.words("um hello there.".split() + "so yeah.".split())
        review = self.dir / "review"
        review.mkdir()
        (review / "captions.json").write_text(json.dumps([
            {"start": 0.0, "end": 0.85, "heard": "um hello there.", "on_screen": "Hello there."},
            {"start": 0.9, "end": 1.45, "heard": "so yeah.", "on_screen": ""}]), encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--words", words)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([text for _, text in self.srt()], ["Hello there."])

    def test_a_caption_line_finds_its_word_however_the_recogniser_split_it(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        lines = self.dir / "captions.txt"
        lines.write_text("Find all of them at\nexample.com.\n", encoding="utf-8")
        for said in ("find all of them at example .com.", "find all of them at exam ple.com.", "find all of them at example.com."):
            r = self.deliver("--file", f"master={src}", "--words", self.words(said.split()), "--captions", lines)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual([text for _, text in self.srt()], ["Find all of them at", "example.com."])

    def text_of(self, name="demo.en.srt"):
        return (self.out / name).read_text(encoding="utf-8")

    def test_captions_of_fast_speech_are_two_rows_that_each_fit(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        words = self.words("every fast talker joins short lines until their caption holds eighty characters".split(), step=0.09)
        r = self.deliver("--file", f"master={src}", "--words", words)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in ("demo.en.srt", "demo.en.vtt"):
            rows = [l for l in self.text_of(name).splitlines() if l and "-->" not in l and not l.isdigit() and l != "WEBVTT"]
            self.assertEqual(len(rows), 2, rows)
            self.assertLessEqual(max(map(len, rows)), 42)

    def test_long_on_screen_text_from_the_review_page_continues_in_the_next_caption(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        said = "the person on the review page wrote a caption that is much longer than two rows of forty two characters can ever hold"
        saved = self.dir / "saved.json"
        saved.write_text(json.dumps([{"start": 0.0, "end": 4.0, "heard": "x", "on_screen": said}]), encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--captions", saved)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        blocks = [b.split("\n") for b in self.text_of().strip().split("\n\n")]
        self.assertEqual(" ".join(" ".join(b[2:]) for b in blocks), said)
        self.assertLessEqual(max(len(row) for b in blocks for row in b[2:]), 42)
        self.assertEqual((blocks[0][1][:12], blocks[-1][1][-12:]), ("00:00:00,000", "00:00:04,000"))
        self.assertEqual([b[1][-12:] for b in blocks[:-1]], [b[1][:12] for b in blocks[1:]])

    def test_a_word_fixed_in_the_burned_captions_is_fixed_in_the_files(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        words = self.words("open cloud code now".split())
        (self.dir / "beats").mkdir()
        (self.dir / "beats" / "captions.json").write_text(json.dumps(
            {"fixes": {"cloud code": "Claude Code"}, "icons": {"open": ["n/open.svg"]}}), encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--words", words)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([text for _, text in self.srt()], ["open Claude Code now"])
        other = self.dir / "other.json"
        other.write_text(json.dumps({"fixes": {"cloud code": "Cloud Coat"}}), encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--words", words, "--caption-options", other)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([text for _, text in self.srt()], ["open Cloud Coat now"])

    def test_the_voice_s_disclosure_reaches_the_platforms_its_config_names(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        line = "Narrated with a voice model."
        (self.dir / "narration").mkdir()
        (self.dir / "narration" / "narration.json").write_text(json.dumps({"disclosure": {
            "default": {"text": line, "placement": "description"}, "youtube": {"text": line, "placement": "none"},
            "x": {"text": line, "placement": "screen"}, "tiktok": {"text": "Cloned voice.", "placement": "description"}}}), encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--summary", "What it shows.", *[
            arg for p in ("youtube", "x", "tiktok", "linkedin") for arg in ("--platform", p)])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        copy = json.loads(self.text_of("platforms.json"))
        self.assertEqual({p: e["text"] for p, e in copy.items()}, {
            "youtube": "What it shows.", "x": "What it shows.", "tiktok": "What it shows.\n\nCloned voice.",
            "linkedin": f"What it shows.\n\n{line}"})
        self.assertEqual(self.deliver("--file", f"master={src}").returncode, 0)
        self.assertIn(line, self.text_of("DELIVERY.md"))

    def test_platform_copy_over_its_limit_stops_with_the_count(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        copy = self.dir / "copy.json"
        copy.write_text(json.dumps({"bluesky": {"text": "a" * 301}}), encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--copy", copy)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("bluesky: text is 301 characters, limit 300", r.stderr)
        self.assertFalse((self.out / "manifest.json").exists())

    def test_a_disclosure_goes_where_the_platform_asks_for_it(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        line = "Narrated with a cloned voice."
        r = self.deliver("--file", f"master={src}", "--title", "T", "--summary", "What it shows.",
                         "--disclosure", line, "--platform", "tiktok", "--platform", "x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        copy = json.loads((self.out / "platforms.json").read_text(encoding="utf-8"))
        self.assertIn(line, copy["tiktok"]["text"])
        self.assertNotIn(line, copy["x"]["text"])
        missing = self.dir / "copy.json"
        missing.write_text(json.dumps({"tiktok": {"text": "What it shows."}}), encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--disclosure", line, "--copy", missing)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("tiktok: text is missing the disclosure line", r.stderr)

    def test_a_short_over_a_minute_with_music_is_flagged_for_claims(self):
        src = clip(self.renders / "v.mp4", size="180x320", volume_db=7, seconds=2)
        self.config.write_text(json.dumps({"platforms": {"youtube-shorts": {"claim_warning_over_seconds": 1}}}),
                               encoding="utf-8")
        r = self.deliver("--file", f"vertical={src}", "--platform", "youtube-shorts", "--credit", "Music: a bed")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("active copyright claim", r.stdout)

    def test_manifest_records_how_each_file_was_made(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        premaster = clip(self.renders / "pre.mp4", volume_db=7, seconds=1)
        Path(f"{src}.render.json").write_text(json.dumps({"run_id": "r1", "window": None}), encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--input", f"master={premaster}",
                         "--step", "master=ffmpeg -i pre.mp4 -vf overlay m.mp4")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        item = self.manifest()[0]
        self.assertEqual(item["source_sha256"], sha(src))
        self.assertEqual(item["render"]["run_id"], "r1")
        self.assertEqual(item["inputs"][0]["sha256"], sha(premaster))
        self.assertIn({"command": "ffmpeg -i pre.mp4 -vf overlay m.mp4"}, item["steps"])
    def test_a_chosen_thumbnail_keeps_its_title(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        thumbs = self.dir / "thumbs"
        thumbs.mkdir()
        (thumbs / "a.jpg").write_bytes(Path(self.jpeg()).read_bytes())
        (thumbs / "manifest.json").write_text(json.dumps([{"variant": "a", "file": "a.jpg", "title": "Say it once"}]),
                                              encoding="utf-8")
        r = self.deliver("--file", f"master={src}", "--asset", f"thumb-a={thumbs / 'a.jpg'}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(next(m for m in self.manifest() if m["variant"] == "thumb-a")["title"], "Say it once")
        self.assertIn("thumb-a: Say it once", (self.out / "DELIVERY.md").read_text(encoding="utf-8"))

    def jpeg(self):
        path = self.dir / "frame.jpg"
        ffmpeg("-f", "lavfi", "-i", "color=navy:size=320x180", "-frames:v", "1", path)
        return path

    def test_delivery_names_the_project_scripts_editbay_does_not_have(self):
        src = clip(self.renders / "m.mp4", volume_db=7)
        (self.dir / "EDIT.md").write_text("brief", encoding="utf-8")
        (self.dir / "snap_cuts_to_silence.py").write_text("def snap(edges):\n    return edges\n", encoding="utf-8")
        r = self.deliver("--file", f"master={src}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("snap_cuts_to_silence.py  2 lines", r.stdout)
        self.assertIn("retro_scan.py", r.stdout)


if __name__ == "__main__":
    unittest.main()
