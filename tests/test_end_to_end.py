"""From a raw take to a delivered file on a machine with no editbay config, by the commands the skills print, with the pinned
HyperFrames. One test: each step works on what the step before it wrote.

The take is made here: a drawn speaker over a floor whose colours move, and fixtures/spoken_take.ogg, 14.6 s of a synthetic voice that
says one line wrong and starts it again. EDITBAY_END_TO_END_DIR=FOLDER keeps the project there to look at."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

import cv2
import numpy as np

from media_delivery import FFMPEG, ROOT, TOOLS, ffmpeg

VOICE = Path(__file__).resolve().parent / "fixtures" / "spoken_take.ogg"
REQUEST = ('Make a short vertical video from my raw take. I flubbed a line in the middle, cut that out. When I say three tools, put '
           '"Cut, check and ship" on screen. Captions please. End on the site name, example.com.')
SAID = ("If you edit video on your phone. You only need three tools to finish a video. "
        "Find all of them at example.com.")
RATE, SIZE = 60, (1080, 1920)
plain = lambda text: "".join(c for c in text.lower() if c.isalnum())


def draw_take(folder, out):
    """A head and shoulders low in a portrait frame, over a floor whose colours move: no face for a detector to find, and the head
    is where the captions would go. The upper half stands still, so reading the text off every changed frame stays quick. The
    speaker shifts in the seat at 5 s, inside the line that comes out, so the join jumps."""
    body = np.zeros((SIZE[1], SIZE[0], 4), np.uint8)
    cv2.rectangle(body, (240, 1240), (840, 1920), (160, 105, 50, 255), -1)
    cv2.circle(body, (540, 1040), 170, (110, 160, 220, 255), -1, cv2.LINE_AA)
    cv2.imwrite(str(folder / "body.png"), body)
    ffmpeg("-f", "lavfi", "-i", f"gradients=s=540x240:r={RATE}:c0=0x18301c:c1=0x1a2852:c2=0x4a2038:n=3:speed=0.02", "-loop", 1, "-framerate", RATE, "-i",
           folder / "body.png", "-i", VOICE, "-filter_complex", "[0]scale=1080:480,pad=1080:1920:0:1440:0x1a2852[g];[g][1]overlay=x='if(lt(t,5),0,48)',format=yuv420p[v]",
           "-map", "[v]", "-map", "2:a", "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-crf", 18, "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-c:a", "aac", "-b:a", "192k", "-ar", 48000, out)


@unittest.skipUnless(shutil.which("uv") and shutil.which("npx"), "needs uv and npx")
class RawTakeToDelivery(unittest.TestCase):
    def setUp(self):
        kept = os.environ.get("EDITBAY_END_TO_END_DIR")
        self.dir = Path(kept or tempfile.mkdtemp()) / "three-tools"
        self.dir.mkdir(parents=True)
        if not kept:
            self.addCleanup(shutil.rmtree, self.dir.parent, True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("EDITBAY_") or k.startswith("EDITBAY_FF")}
        self.env.update(EDITBAY_CONFIG=str(self.dir / "no-config.json"), PYTHONIOENCODING="utf-8")
        self.steps = []

    def eb(self, tool, *args, code=0):
        """uv run $EB/tools/TOOL ARGS in the project folder, as the skills write it."""
        started = time.time()
        env = {k: v for k, v in self.env.items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")}
        r = subprocess.run([shutil.which("uv"), "run", str(TOOLS / tool), *map(str, args)], cwd=self.dir, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.steps.append(f"{time.time() - started:5.0f}s {tool} {' '.join(map(str, args))[:90]}")
        said = r.stdout + r.stderr
        self.assertEqual(code, r.returncode, "\n".join([*self.steps, said[-5000:]]))
        self.assertNotIn("Traceback", said)
        return said

    def json(self, name):
        return json.loads((self.dir / name).read_text(encoding="utf-8"))

    def write(self, name, data):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data, indent=1), encoding="utf-8")

    def test_a_raw_take_becomes_a_delivered_video(self):
        try:
            self.brief()
            self.intake()
            self.transcript()
            self.cut()
            self.beats()
            self.build()
            self.verify()
            self.deliver()
        finally:
            print("\n".join(self.steps))

    def brief(self):
        """video-director 2"""
        self.write("request.md", REQUEST)
        self.eb("edit_brief.py", "start", "EDIT.md", "--watched-on", "phone", "--title", "Three tools")
        text = (self.dir / "EDIT.md").read_text(encoding="utf-8").replace("1. \n2. \n3. \n", "1. This saves you an hour\n2. Three tools\n3. Edit from the couch\n")
        for field, value in (("Goal", "the viewer looks the tools up"), ("Audience", "people who edit on a phone"), ("Why it matters to them", "it saves an hour"),
                             ("Brand", "neutral"), ("Delivery profile", "shorts")):
            text = text.replace(f"- {field}:", f"- {field}: {value}", 1)
        self.write("EDIT.md", text.replace('" |  |  |', '" | `deliver/three-tools-review.mp4` | 1 |'))
        self.eb("edit_brief.py", "check", "EDIT.md")

    def intake(self):
        """footage-intake 2 to 4"""
        (self.dir / "media").mkdir()
        with tempfile.TemporaryDirectory() as folder:
            draw_take(Path(folder), self.dir / "media" / "take.mp4")
        said = self.eb("media_probe.py", "media/", "--json", "media/inventory.json", "--md", "media/INVENTORY.md")
        self.assertNotIn("conform:", said)
        self.eb("contact_sheet.py", "media/take.mp4", "--every", 5, "--out", "media/sheets/take")
        (self.dir / "media" / "audio").mkdir()
        ffmpeg("-i", self.dir / "media/take.mp4", "-vn", "-ac", 1, "-ar", 16000, "-c:a", "pcm_s16le", self.dir / "media/audio/take.wav")
        self.eb("faces.py", "media/take.mp4", "--json", "media/take.faces.json", "--sheet", "media/faces.jpg")
        found = self.json("media/take.faces.json")
        self.assertEqual("skin tone", found["found_by"])
        x0, y0, x1, y1 = found["keep_clear"]
        self.assertTrue(x0 < 370 / 1080 and x1 > 710 / 1080 and y0 < 870 / 1920 and y1 > 1210 / 1920, found["keep_clear"])

    def transcript(self):
        """transcript-reconcile 1 to 3, with the small model a processor runs in seconds"""
        self.write("transcript/glossary.json", {"terms": [{"canonical": "example.com", "variants": ["example dot com"], "why": "the request names the site"}]})
        self.write("transcript/patches.json", {"patches": []})
        self.write("vocab.txt", "example.com")
        whisper = ("transcribe_faster_whisper.py", "media/audio/take.wav", "--model", "small.en", "--prompt-file", "vocab.txt")
        self.eb(*whisper, "--verbatim", "--out", "transcript/t.v3")
        self.eb(*whisper, "--batched", "--out", "transcript/t.turbo")
        self.eb("reconcile.py", "--primary", "transcript/t.v3.json", "--secondary", "transcript/t.turbo.json", "--glossary", "transcript/glossary.json",
                "--patches", "transcript/patches.json", "--audio", "media/audio/take.wav", "--title", "Three tools", "--out", "transcript/final")

    def cut(self):
        """rough-cut 2 to 5: the flubbed line goes, and every word of the good take stays"""
        self.eb("cut_plan.py", "transcript/final.json", "--media", "media/take.mp4", "--out", "cut/")
        offered = [s["id"] for s in self.json("cut/edl.json")["suggested"]]
        self.eb("cut_plan.py", "--replan", "cut/edl.json", *(["--cut", ",".join(offered)] if offered else []))
        self.eb("cut_render.py", "cut/edl.json", "--fcpxml", "cut/cut.fcpxml")
        self.assertEqual(plain(SAID), plain("".join(w["text"] for w in self.json("cut/words.cut.json"))))
        self.eb("transcript_diff.py", "cut/words.cut.json", "cut/cut.mp4", "--asr-model", "small.en")
        self.eb("contact_sheet.py", "cut/cut.mp4", "--joins")
        self.eb("av_qa.py", "cut/cut.mp4", "--expect-fps", RATE, "--min-silence", 1.0)
        self.eb("cut_review.py", "cut/edl.json")
        self.eb("cut_plan.py", "--lock", "cut/edl.json", "--by", "agent")
        self.eb("edl.py", "--check-lock", "cut/")

    def beats(self):
        """beat-sheet 2 and 3: the site name is asked for at the end, and the check says how long it has to stay"""
        words = self.json("cut/words.cut.json")
        self.length = round((words[-1]["end"] + 3.0) * RATE) / RATE
        closing = next(w["start"] for w in words if plain(w["text"]) == "find")
        source = lambda says: {"says": says, "from": "../request.md"}
        sheet = {"timeline": "cut", "words": "../cut/words.cut.json", "faces": "../media/take.faces.json", "fps": RATE, "duration": self.length,
                 "size": "1080x1920", "profile": "shorts", "composition": "index.html", "mode": "strict", "cues": [
                     {"id": "C01", "anchor": "If you edit", "offset": -0.5, "until_start": "need three", "kind": "title", "zone": "top",
                      "content": {"title": "Editing on your phone"}, "why": "says what the video is about"},
                     {"id": "C02", "anchor": "three tools", "offset": -0.3, "until_start": "Find all", "kind": "side-card", "zone": "top",
                      "content": {"title": "Cut, check and ship"}, "source": source("Cut, check and ship"), "why": "the request asks for it on these words"},
                     {"id": "C03", "anchor": "Find all", "hold": round(self.length - closing, 4), "kind": "title", "zone": "top", "role": "cta",
                      "content": {"title": "example.com"}, "source": source("End on the site name, example.com."), "why": "the request ends on it"}],
                 "planned": [{"kind": k, "from": round(words[-1]["end"], 2), "to": self.length} for k in ("silence", "hold", "takeover")]}
        self.write("beats/beats.json", sheet)
        self.eb("jump_cover.py", "cut/", "--beats", "beats/beats.json", "--fix", "beats/beats.json")
        self.eb("beats_check.py", "beats/beats.json", "--brand", ROOT / "brands" / "neutral.json", "--strict")

    def build(self):
        """sound-bed 4, motion-build 1 and 3, render, sound-bed 5"""
        brand = ROOT / "brands" / "neutral.json"
        self.eb("mix.py", "--out", "sound/mix.wav", "--duration", self.length, "--voice", "cut/cut.mp4", "--target", -14, "--tp", -1.5)
        self.eb("hf_scaffold.py", "--beats", "beats/beats.resolved.json", "--brand", brand, "--out", "hf/", "--size", "1080x1920", "--audio", "sound/mix.wav",
                "--base", "cut/cut.mp4", "--captions", "cut/words.cut.json", "--profile", "shorts")
        self.eb("hf.py", "lint", "hf/")
        self.eb("hf.py", "check", "hf/", "--json", "--at", 0, "--at-transitions", "--check-timeout", 180)
        self.eb("text_check.py", "hf/", "--brand", brand, "--beats", "beats/beats.resolved.json", "--dwell", "--json", "qa/text.json")
        self.eb("brand_logos.py", "--check-screen", "hf/")
        self.eb("hf.py", "render", "hf/", "--fps", RATE, "--quality", "high", "-o", "renders/review.mp4")
        self.eb("remux_audio.py", "renders/review.mp4", "sound/mix.wav", "--out", "renders/final.mp4", "--target", -14, "--tp", -1.0)

    def verify(self):
        """render-verify 2 and 3: the first run asks for LOOK.md and nothing else, the second passes"""
        said = self.eb("verify_report.py", "renders/final.mp4", code=1)
        report = self.json("qa/report.json")
        self.assertEqual(["look"], [g["gate"] for g in report["gates"] if g["status"] == "FAIL"], said)
        self.assertLessEqual({"hyperframes-check", "text", "preview", "av-qa", "loudness", "words", "word-times", "captions", "keep-edges", "cut-lock",
                              "face-clear", "caption-look", "jump-joins", "closing-text", "request", "leak"}, {g["gate"] for g in report["gates"]})
        shots = [f"0:{s['start']:05.2f} the speaker, with heading {'abcdefghijklmnopqrstuvwxyz'[i] * 3} of the beat sheet" for i, s in enumerate(self.json("qa/frames.json")["shots"])]
        self.write("qa/LOOK.md", "\n".join([report["sha256"][:12], *shots]) + "\n")
        self.assertRegex(self.eb("verify_report.py", "renders/final.mp4"), r"\nPASS: \d+ of \d+ gates found nothing")

    def deliver(self):
        """delivery-pack 3 and 4, video-director 8"""
        self.eb("deliver.py", "--out", "deliver/", "--slug", "three-tools", "--file", "review=renders/final.mp4", "--words", "cut/words.cut.json",
                "--beats", "beats/beats.resolved.json", "--title", "Three tools", "--summary", "Edit on your phone.")
        self.assertIn("Watch this:", (self.dir / "deliver/DELIVERY.md").read_text(encoding="utf-8"))
        self.assertTrue((self.dir / "deliver/three-tools.en.srt").is_file())
        self.eb("edit_brief.py", "check", "EDIT.md", "--finished")
        self.eb("review_page.py", "build", "deliver/", "--title", "Three tools")


if __name__ == "__main__":
    unittest.main()
