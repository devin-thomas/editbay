#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Check a render. One command finds the project around the file, runs every gate that kind of video has, and says PASS or
what to fix.

Usage:
  verify_report.py renders/review.mp4
It writes qa/REPORT.md, qa/report.json and the sheets to look at, and exits 0 on PASS, 1 on FAIL. Each failed gate prints
the measured fault with its time and the next command. PASS means that every gate below that this video has a part for (a
voice, captions, a cut list, a beat grid, a composition...) ran on these exact bytes and found nothing; the report carries
the file's sha256 and the editbay version, and .editbay/records.jsonl gets the verdict (tools/records.py), which delivery and
the critic read. Each gate prints a line as it ends and its result is kept at once, so a run that was stopped goes on where it
was. On the same bytes only what can have changed is measured again: a gate on the picture or the sound alone rests on the file,
the plan and the tools, the others on the project's files too. A transcript, a face map, preview stills and sheets are made when they are missing.

Where the inputs come from: tools/edit_project.py (print what it finds with `edit_project.py VIDEO`). Planned holds, fades,
black, quiet and flashes are facts of the edit and live in the beat sheet ("planned"). Any input can be named by hand:
  --project DIR  --out DIR  --config FILE  --profile NAME  --size WxH  --beats F  --hf-project DIR  --brand F  --min PX
  --expected WORDS.json  --heard TRANSCRIPT.json  --captions F  --mix WAV  --edl F [--edl-source F]  --grid F [--half]
  --faces F --source F [--face-mode diff|detect|area] [--face-offset S] [--face-skip a-b,...]  --patterns F  --notes F
  --style acceptance.json  --expect-duration S  --allow-black a:b,...  --allow-freeze a:b,...  --allow-silence a:b,...
A repair:
  verify_report.py renders/new.mp4 --against renders/kept.mp4 --changed 12:15.5     also proves nothing else changed
  With review/notes.json and an earlier PASS on file, that comparison runs by itself, on the shots the notes name.

Adding a gate is one row in GATES: its name, the videos it is for, its tool, how to run it, and how to fix what it finds. A row
whose tool is not in tools/ yet starts to count when the file arrives.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import cached_property
from typing import Callable

import closing_text
import edit_project
import records
import shot_text
import version_check
from ffpin import FFMPEG
from edit_project import HERE, ROOT, read_json, read_text, sha256
from output_path import output_path
from shot_text import clock

FAULT_LINE = re.compile(r"^(?:- )?(?:FAULT|ERROR|FINDING|FAIL|FLAG|COVERED|LEAK|FIX)\b")
VERDICT_LINE = re.compile(r"\bMISS$|\bFAIL\b")   # tools that mark the measured line itself
VOICE_WORDS = 5   # a transcript this long means somebody speaks
ROWS = 6          # shots or cuts on one sheet


def tool_path(name):
    return os.path.join(HERE, name)


def has_tool(name, option=""):
    return os.path.isfile(tool_path(name)) and option in read_text(tool_path(name))


def command(name, *args):
    return " ".join(["uv", "run", tool_path(name), *(f'"{a}"' if " " in str(a) else str(a) for a in args)])


def run_tool(name, *args):
    """(exit code, output) of a sibling tool, through uv so that it gets the packages it declares."""
    uv = shutil.which("uv")
    runner = [uv, "run", "-q"] if uv else [sys.executable]
    r = subprocess.run([*runner, tool_path(name), *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout + ("\n" + r.stderr if r.returncode or not r.stdout else "")).strip()


@dataclass
class Result:
    faults: list = field(default_factory=list)
    detail: str = ""
    evidence: str = ""
    broken: bool = False   # the measurement itself stopped: the next step is to make it run


@dataclass
class Looked:
    said: dict      # {shot number: what it shows}
    carried: set    # the shots whose words come from an earlier render
    similar: dict   # {shot number: the words of a shot of an earlier render that looks nearly like it}
    pasted: list    # [(shot numbers, the line they share)]


class Run(edit_project.Project):
    """The project plus what this run has measured on the file."""

    def __init__(self, video, out, options, **given):
        super().__init__(video, **given)
        self.o, self.out, self.pages = options, out, {}
        os.makedirs(out, exist_ok=True)

    def file(self, name):
        return os.path.join(self.out, name)

    def fresh(self, name):
        """The path for a measurement about to be made, without the one before: a tool that stops may not leave that as its result."""
        if os.path.isfile(self.file(name)):
            os.remove(self.file(name))
        return self.file(name)

    def write(self, name, data):
        with open(self.file(name), "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, ensure_ascii=False)
        return self.file(name)

    @cached_property
    def digest(self):
        return sha256(self.video)

    @cached_property
    def plan(self):
        return self.write("plan.json", self.planned)

    @cached_property
    def frames(self):
        """Every picture gate from one decode of the file, kept for as long as the file, the plan and the tools are the same."""
        gates = "blank,cut-frame,spike,stutter,flash,seam" + (",hot-pixels" if self.is_3d else "")
        kept, key, now = read_json(self.file("frames.json")), self.file("frames.key"), f"{self.resting['file']} {gates}"
        if kept and read_text(key) == now:
            return kept
        code, text = run_tool("frame_metrics.py", self.video, "--gate", gates, "--plan", self.plan, "--json", self.fresh("frames.json"))
        data = read_json(self.file("frames.json"))
        if data is None or code not in (0, 1):
            raise RuntimeError(f"frame_metrics did not finish: {text[-600:]}")
        with open(key, "w", encoding="utf-8") as fh:
            fh.write(now)
        return data

    @cached_property
    def pictures(self):
        """The sheets to look at, made once for a file: every shot from its first frame to its last, and five frames around every cut."""
        last = read_json(self.file("report.json"), {}) or {}
        same = [t["start"] for t in last.get("shot_table", [])] == [s["start"] for s in self.frames["shots"]]
        if same and last.get("sha256") == self.digest and last.get("sheets") and all(map(os.path.isfile, last["sheets"])) and self.prints():
            return last["sheets"]
        return sheets(self)

    def prints(self):
        """The print of each shot (shot_text.py), from the pictures of its sheets."""
        taken, shots = read_json(self.file("prints.json"), []) or [], self.frames["shots"]
        each = len(taken) // len(shots)
        if each * len(shots) != len(taken) or each < 3:
            return []
        raw = [base64.b64decode(p) for p in taken]
        return [shot_text.pack([raw[k], raw[k + each // 2], raw[k + each - 1]]) for k in range(0, len(raw), each)]

    @cached_property
    def looked(self):
        """What the shots show: their words from LOOK.md, and for a shot that an earlier render had too, the words it had there.
        LOOK.md gets a line for every other shot, with its time, for the words to come."""
        shots, pages = self.frames["shots"], list(dict.fromkeys([self.file("LOOK.md"), self.path("qa", "LOOK.md")]))
        said, similar = {}, {}
        for page in reversed(pages):
            found, again = shot_text.described(read_text(page), self.digest, shots)
            said, similar = said | found, similar | again
        similar = {i: words for i, words in similar.items() if i not in said}
        marks, seconds = self.prints() if self.pictures else [], [s["end"] - s["start"] for s in shots]
        carried = set()
        if marks:
            kept = shot_text.Kept(self.path(".editbay", "shots.json"))
            carried = {i for i in range(1, len(shots) + 1) if i not in said and i not in similar and kept.words(marks[i - 1], seconds[i - 1])}
            kept.keep([(marks[i - 1], seconds[i - 1], words) for i, words in said.items()])
            said |= {i: kept.words(marks[i - 1], seconds[i - 1]) for i in carried}
            near = {i: kept.nearly(marks[i - 1], seconds[i - 1]) for i in range(1, len(shots) + 1) if i not in said and i not in similar}
            similar |= {i: words for i, words in near.items() if words}
        rows = {i: said[i] if i in carried else f"{shot_text.WAS} {similar[i]}" if i in similar else "" for i in range(1, len(shots) + 1) if i in carried or i not in said}
        if rows:
            text = shot_text.with_rows(read_text(pages[0]), self.digest, shots, rows)
            with open(pages[0], "w", encoding="utf-8") as fh:
                fh.write(text)
        self.pages = {p: sha256(p) for p in pages if os.path.isfile(p)}
        return Looked(said, carried, similar, shot_text.pasted(said, marks) if marks else [])

    @cached_property
    def resting(self):
        return basis(self)

    @cached_property
    def av(self):
        p, args = self.profile, ["--require-content-ends", "--plan", self.plan]
        if p["fps"]:
            args += ["--expect-fps", p["fps"]]
        if self.o.size:
            args += ["--expect-size", self.o.size]
        elif p["width"] and p["height"]:   # a master is the profile's frame at a whole multiple
            times = max(1, self.info["width"] // p["width"])
            args += ["--expect-size", f"{p['width'] * times}x{p['height'] * times}"]
        length = self.o.expect_duration or self.composition_length
        if length:
            args += ["--expect-duration", length]
        for key in ("max_seconds", "max_mb"):
            if p[key]:
                args += [f"--{key.replace('_', '-')}", p[key]]
        if self.expected and self.timed:
            args += ["--voice", self.planned_words, "--voice-offset", self.voice_offset()]
        if self.mix:
            args += ["--mix", self.mix]
        code, text = run_tool("av_qa.py", self.video, "--json", self.fresh("av_qa.json"), *args)
        data = read_json(self.file("av_qa.json"))
        if data is None or code not in (0, 1):
            raise RuntimeError(f"av_qa did not finish: {text[-600:]}")
        return data

    @cached_property
    def texts(self):
        """(exit code, output) of the text check, whose text.json also says where each caption is."""
        return run_tool("text_check.py", *text_args(self, "--dwell", "--json", self.file("text.json")))

    @cached_property
    def composition_length(self):
        root = re.search(r"<[^>]*data-composition-id[^>]*>", self.html)
        length = re.search(r'data-duration="([\d.]+)"', root[0]) if root else None
        return float(length[1]) if length else None

    @cached_property
    def is_3d(self):
        return bool(re.search(r"three(?:\.module|\.min)?\.js|WebGLRenderer|<canvas\b", self.html)) or \
            any(os.path.isdir(self.path(d)) for d in ("blender", "cg", "scene"))

    @cached_property
    def planned_words(self):
        return self.write("expected.words.json", [{"text": t, "start": a, "end": b} for a, b, t in self.expected])

    @cached_property
    def heard(self):
        """The render's own transcript, made once per file. Only names go in as a hint: a recogniser that is given the script
        repeats it, whatever was said."""
        if self.o.heard:
            return os.path.abspath(self.o.heard)
        path = self.file("heard.json")
        known = read_json(path)
        if isinstance(known, dict) and known.get("sha256") == self.digest:
            return path
        names = self.file("names.txt")
        with open(names, "w", encoding="utf-8") as fh:
            fh.write(", ".join(proper_names(self.expected)))
        text = transcribe(self, names)
        made = read_json(path)
        if not isinstance(made, dict) or "segments" not in made:
            raise RuntimeError(f"the transcription of the render did not finish: {text[-600:]}")
        self.write("heard.json", {**made, "sha256": self.digest})
        return path

    @cached_property
    def voiced(self):
        """Somebody speaks in this video: its words, script or cut list say so; else, without a beat grid, the transcript does."""
        if self.expected or self.edl:
            return True
        if not self.audio or self.grid or (self.config.get("job") or {}).get("kind") == "music":   # a song's words are nobody's script
            return False
        return len(edit_project.words_of(self.heard)) >= VOICE_WORDS

    @cached_property
    def face_map(self):
        """The face map: the project's, or made here for a talking cut that has graphics over it."""
        if self.faces and (read_json(self.faces, {}) or {}).get("keep_clear"):
            return self.faces
        source = self.o.source or self.first("cut/cut.mp4", "cut/*.mp4") if self.faces or self.edl and self.hf else None
        if not source:
            return None
        code, text = run_tool("faces.py", source, "--json", self.file("faces.json"))
        made = read_json(self.file("faces.json"), {}) or {}
        if not made.get("keep_clear"):
            raise RuntimeError(f"{command('faces.py', source, '--json', self.file('faces.json'))} made no face map: {text[-300:]}")
        return self.write("faces.json", {**made, "video": source})

    @cached_property
    def face_source(self):
        if self.edl and not self.o.source and self.first("cut/cut.mp4"):
            return self.first("cut/cut.mp4")   # the map may be of the raw take, whose clock is another one than the render's
        named = self.o.source or (read_json(self.face_map, {}) or {}).get("video")
        beside = [named, os.path.join(os.path.dirname(self.face_map or ""), named or ""), self.path(named or "")]
        return next((p for p in beside if p and os.path.isfile(p)), None) or self.first("cut/cut.mp4")

    @cached_property
    def stills(self):
        """A folder of preview stills of the composition as it is now: the newest hf.py snapshot, made here when there is none."""
        folder = newest_stills(self.hf)
        if not folder:
            shots = sorted(self.frames["shots"], key=lambda s: s["start"] - s["end"])[:4]
            times = ",".join(f"{(s['start'] + s['end']) / 2:.2f}" for s in sorted(shots, key=lambda s: s["start"]))
            code, text = run_tool("hf.py", "snapshot", self.hf, "--at", times)
            folder = newest_stills(self.hf)
            if code or not folder:
                raise RuntimeError(f"{command('hf.py', 'snapshot', self.hf, '--at', times)} made no stills: {text[-400:]}")
        return folder

    @cached_property
    def closing(self):
        """[(words, who asked)] the piece ends on. The sheet's last cue counts for a render of the whole piece."""
        whole = abs(float(self.beats.get("duration") or self.duration) - self.duration) <= 1.0
        carded = (read_json(self.brand, {}) or {}).get("end_card")   # the brand's card is the ending, and its own gate proves it
        return closing_text.wanted(self.brief, self.beats.get("cues") or [], self.duration) if whole and not carded else []

    @cached_property
    def kept(self):
        """The version this render has to match outside its changes."""
        if self.o.against:
            return os.path.abspath(self.o.against)
        last = read_json(self.file("last-pass.json"), {}) or {}
        path = last.get("video")
        if self.notes and path and os.path.isfile(path) and last.get("sha256") != self.digest and sha256(path) == last.get("sha256"):
            return path
        return None

    @cached_property
    def changed(self):
        """The ranges the repair was meant to touch: --changed, and the shot under every note of the last round."""
        parts = [p for p in (self.o.changed or "").split(",") if p]
        notes = read_json(self.notes, []) or [] if self.notes and not self.o.changed else []
        last = max((n.get("round") or 0 for n in notes), default=0)
        shots = self.frames["shots"]
        for note in notes:
            t = seconds(note.get("time"))
            if t is not None and (note.get("round") or 0) == last:
                shot = next((s for s in shots if s["start"] <= t < s["end"]), None)
                parts.append(f"{shot['start']}:{shot['end']}" if shot else f"{max(0, t - 2):g}:{t + 2:g}")
        merged = []
        for a, b in sorted(tuple(float(x) for x in p.split(":")) for p in parts):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(b, merged[-1][1])
            else:
                merged.append([a, b])
        return ",".join(f"{a:g}:{b:g}" for a, b in merged)


def glob_files(folder):
    return [os.path.join(folder, f) for f in os.listdir(folder) if re.search(r"at-[\d.]+s\.\w+$", f)] if os.path.isdir(folder) else []


def newest_stills(hf):
    """The newest folder of stills taken after the page was last written. HyperFrames 0.10 gives each snapshot a folder of its own
    under .hyperframes/artifacts/snapshots/; earlier versions wrote them all into snapshots/."""
    page = os.path.getmtime(os.path.join(hf, "index.html"))
    places = [os.path.join(hf, "snapshots"), *glob.glob(os.path.join(glob.escape(hf), ".hyperframes", "artifacts", "snapshots", "*"))]
    fresh = [(min(map(os.path.getmtime, files)), place) for place in places if (files := glob_files(place))]
    return max((f for f in fresh if f[0] >= page), default=(0, None))[1]


def seconds(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    t = 0.0
    for part in re.findall(r"[\d.]+", str(value).split("-")[0]):
        t = t * 60 + float(part)
    return t


def proper_names(words):
    """Capitalised words in the middle of a sentence."""
    found = []
    for (_, _, before), (_, _, word) in zip(words, words[1:]):
        name = word.strip(".,?!:;\"'()")
        if name[:1].isupper() and name != "I" and not name.startswith("I'") and not before.rstrip("\"')").endswith((".", "?", "!", ":")):
            found.append(name)
    return list(dict.fromkeys(found))


def transcribe(run, names):
    """qa/heard.json through the GPU host when the config has one, else on this machine."""
    sound, said = run.file("heard.wav"), ""
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", run.video, "-vn", "-ac", "1", "-ar", "16000", sound], check=True)
    hint = ["--prompt-file", names] if os.path.getsize(names) else []
    try:
        if (run.config.get("gpu_host") or {}).get("ssh"):
            _, said = run_tool("asr_remote.py", sound, "--out-dir", run.out, "--stem", "heard", "--models", "large-v3-turbo",
                               "--config", run.config_path, *hint)
            if os.path.isfile(run.file("heard.turbo.json")):
                os.replace(run.file("heard.turbo.json"), run.file("heard.json"))
                return said
        _, said = run_tool("transcribe_faster_whisper.py", sound, "--model", "small.en", "--device", "cpu", "--compute", "int8",
                           "--out", run.file("heard"), *hint)
        return said
    finally:
        for extra in ("heard.wav", "heard.srt", "heard.txt", "heard.turbo.srt", "heard.turbo.txt"):
            if os.path.exists(run.file(extra)):
                os.remove(run.file(extra))


# --- how a gate runs ------------------------------------------------------------------------------------------------

def stopped(code, text):
    """A tool that crashed says nothing about the video: its gate reports the tool."""
    if code and "Traceback (most recent call last)" in text:
        raise RuntimeError(text.strip().splitlines()[-1])


def call(name, args, evidence=""):
    """A gate that is one tool: its exit code decides, its fault lines are the faults."""
    def check(run):
        return outcome(name, *run_tool(name, *args(run)), evidence)
    return check


def outcome(name, code, text, evidence=""):
    """A tool's run as a gate's result."""
    stopped(code, text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    named = [line for line in lines if FAULT_LINE.search(line)] or [line for line in lines if VERDICT_LINE.search(line)]
    faults = [re.sub(r"^(?:- )?(?:FAULT|ERROR|FINDING|FIX)\s+", "", line) for line in named] if code else []
    if code and not faults:
        raise RuntimeError(" ".join(lines[-3:]) or f"{name}: exit code {code}")
    return Result(faults, lines[-1] if lines else "", evidence)


def listed(source, gate, evidence):
    """A gate whose faults come from a measurement several gates share."""
    def check(run):
        faults = [f["text"] if isinstance(f, dict) else f for f in getattr(run, source)["faults"].get(gate, [])]
        return Result(faults, f"{len(faults)} faults", evidence)
    return check


def check_composition(run):
    code, text = run_tool("hf.py", "check", run.hf, "--json", "--at-transitions")
    stopped(code, text)
    start = text.find("{")
    try:
        data = json.JSONDecoder().raw_decode(text[start:])[0] if start >= 0 else {}
    except json.JSONDecodeError:
        data = {}
    run.write("hyperframes-check.json", data or {"output": text})
    if data.get("ok"):
        return Result([], ", ".join(k for k, v in data.items() if isinstance(v, dict) and v.get("ok")) + " ok", "hyperframes-check.json")
    if data.get("phase"):
        return Result([f"the browser check stopped in its {data['phase']} phase: {str(data.get('detail', ''))[:200]}"], "",
                      "hyperframes-check.json", broken=True)
    bad = [f"{k}: {json.dumps(v.get('findings') or v.get('errors') or v, ensure_ascii=False)[:300]}"
           for k, v in data.items() if isinstance(v, dict) and v.get("ok") is False]
    return Result(bad or [text[-600:] or f"hf.py check exited {code}"], "", "hyperframes-check.json")


def check_debug_labels(run):
    found = re.findall(r"<[^>]*\bdata-debug\b[^>]*>", run.html)
    return Result([f"the composition draws a debug label: {tag[:120]}" for tag in found], "the review copy is the published picture")


def check_words(run):
    if not run.audio:
        return Result(["somebody should speak in this video and the file has no audio track"])
    if not run.expected:
        return Result([f"{len(edit_project.words_of(run.heard))} words are spoken and the project has no script, narration or word list to hold them against"],
                      "", "heard.json")
    args = ["--media", run.video, *(["--edl", run.edl] if run.edl and os.path.basename(run.expected_how or "") == "words.cut.json" else [])]
    return call("transcript_diff.py", lambda r: [r.planned_words, r.heard, "--json", r.file("words.json"), *args], "words.json")(run)


def jump_list(run):
    """cut/JUMPS.json of the cut this build stands on, when the build is more than the cut itself."""
    path = os.path.join(os.path.dirname(run.edl), "JUMPS.json") if run.edl and (run.hf or run.beats_path) else None
    return path if path and os.path.isfile(path) and os.path.dirname(run.video) != os.path.dirname(os.path.abspath(path)) else None


def base_start(run):
    """Where the cut starts in the composition."""
    tag = re.search(r'<video[^>]*\bid="base"[^>]*>', run.html)
    value = lambda name: float((re.search(rf'data-{name}="([\d.]+)"', tag[0]) or [0, 0])[1]) if tag else 0.0
    return round(value("start") - value("media-start"), 3)


def check_jumps(run):
    return call("jump_cover.py", lambda r: [os.path.dirname(r.edl), "--beats", r.first("beats/beats.resolved.json") or r.beats_path, "--render", r.video,
                                            "--offset", base_start(r), "--json", r.file("jumps.json")], "jumps.json")(run)


def fix_jumps(run):
    sheet = run.first("beats/beats.json") or run.beats_path
    add = command("jump_cover.py", os.path.dirname(run.edl), "--beats", run.first("beats/beats.resolved.json") or run.beats_path, "--render", run.video,
                  "--offset", base_start(run), "--fix", sheet)
    steps = [command("beats_check.py", sheet, "--brand", run.brand or os.path.join(ROOT, "brands", "neutral.json"))]
    return " && ".join([add, *(rebuild(run, "jumps") if run.hf else steps)])


def check_lock(run):
    now, lock = sha256(run.edl), run.lock
    same = now == lock.get("edl_sha256")
    return Result([] if same else [f"{os.path.basename(run.edl)} changed after {lock.get('accepted_by', 'the creator')} accepted the cut "
                                   f"on {lock.get('accepted_at', '?')} ({lock.get('edl_sha256', '')[:12]} then, {now[:12]} now)"],
                  f"accepted by {lock.get('accepted_by', '?')}")


def found_by(run):
    return (read_json(run.face_map, {}) or {}).get("found_by", "face")


def fix_faces(run):
    if found_by(run) != "centred speaker":
        return "move the card to a free zone from the face map; a takeover that is meant gets \"cover_face\": true on its cue"
    return (f"nobody was found in {os.path.basename(run.face_source)}, so the middle of the frame was kept clear for a centred speaker. Look at the "
            "frames above. A cue that fills the frame on purpose gets \"cover_face\": true; a speaker who sits elsewhere gets a box: "
            + command("faces.py", run.face_source, "--speaker", "X0,Y0,X1,Y1", "--json", run.face_map))


def check_look(run):
    """LOOK.md says what each shot of this file shows, in words that fit that shot alone."""
    look, shots = run.looked, run.frames["shots"]
    faults = [f"shot {i}, {shot_text.span(s)}, has no words in LOOK.md" for i, s in enumerate(shots, 1) if i not in look.said]
    faults += [f"shots {', '.join(map(str, numbers))} have the same line and different pictures: \"{line}\"" for numbers, line in look.pasted]
    return Result(faults, f"all {len(shots)} shots are described" + (f", {len(look.carried)} of them in an earlier render" if look.carried else ""), "LOOK.md")


def fix_look(run):
    """The sheets that show the open shots, and no others."""
    look, shots = run.looked, len(run.frames["shots"])
    open_ = sorted({i for i in range(1, shots + 1) if i not in look.said} | {i for numbers, _ in look.pasted for i in numbers})
    pages = [f"{run.file('shots')}_{p:02d}.jpg" for p in sorted({(i - 1) // ROWS + 1 for i in open_})]
    pages += [f"{run.file('cuts')}_{p:02d}.jpg" for p in sorted({(cut - 1) // ROWS + 1 for i in open_ for cut in (i - 1, i) if 0 < cut < shots})]
    named = ", ".join(pages) if len(pages) < len(run.pictures) else f"{run.file('shots')}_*.jpg, {run.file('cuts')}_*.jpg"
    was = f" ({len(look.similar)} lines open with \"{shot_text.WAS}\" and what the shot showed in an earlier render: correct that and take \"{shot_text.WAS}\" off)" if look.similar else ""
    return (f"open the sheets ({named}), write on each line of {run.file('LOOK.md')} under {run.digest[:12]} what that shot shows{was}, and run this again: "
            + command("verify_report.py", run.video))


def check_faces(run):
    skip = ",".join(f"{p['from']}-{p['to']}" for p in run.planned if p["kind"] == "takeover")
    base = ["--source", run.face_source, "--render", run.video, "--faces", run.face_map, "--offset", run.o.face_offset, "--skip", skip,
            "--json", run.file("face_clear.json")]
    # A graded or zoomed base differs everywhere: then look for the face, or for the area when the footage shows no face.
    modes = [run.o.face_mode] if run.o.face_mode else ["diff", "detect" if found_by(run) == "face" else "area"]
    for mode in modes:
        result = call("face_clear.py", lambda r: [*base, "--mode", mode], "face_clear.json")(run)
        if not result.faults:
            break
    return result


def text_step(run):
    """What the text check found decides the step: a text outside the zone moves, one up too briefly gets time."""
    kinds = {e["check"] for e in (read_json(run.file("text.json"), {}) or {}).get("errors", [])}
    again = command("text_check.py", *text_args(run, "--dwell"))
    timed = command("text_check.py", *text_args(run, "--dwell", "--fix", *(["--beats", run.first("beats/beats.json")] if run.first("beats/beats.json") else [])))
    steps = []
    if "zone" in kinds:
        steps.append("move each text outside the safe zone as its line above says")
    if kinds & {"size", "broken"}:
        steps.append("raise the size or widen the box of each line above")
    if kinds - {"zone", "size", "broken", "dwell", "crossed"}:
        steps.append("change each text as its line above says")
    if not kinds or kinds & {"dwell", "crossed"}:
        steps.append(f"let the tool time them: {timed}")
    return "; ".join(steps) + ("" if not kinds or kinds & {"dwell", "crossed"} else f"; then: {again}")


def check_caption_look(run):
    """Burned captions on the encoded frames: every word off what is behind it, and none on the speaker's face."""
    run.texts
    footage = 'id="cutout"' not in run.html and run.face_map and run.face_source   # a cutout stands elsewhere than in its footage
    return call("face_clear.py", lambda r: ["--mode", "captions", "--only-captions", "--render", r.video, "--text", r.file("text.json"),
                                            *(["--faces", r.face_map, "--source", r.face_source, "--offset", r.o.face_offset] if footage else []),
                                            "--json", r.file("caption_look.json")], "caption_look.json")(run)


def check_disclosure(run):
    line = run.disclosure()
    plain = lambda t: re.sub(r"\W+", " ", t).strip().lower()
    page = plain(re.sub(r"<(script|style)\b.*?</\1>|<[^>]+>", " ", run.html, flags=re.S))
    return Result([] if plain(line) in page else [f'the brief puts this line on screen and the composition does not hold it: "{line}"'],
                  "the line is in the composition")


def check_notes(run):
    faults = []
    for n in read_json(run.notes, []) or []:
        if n.get("question"):
            continue   # answered: the reply on the page is a question back
        if n.get("state") != "done" or not str(n.get("evidence") or "").strip():
            what = "is open" if n.get("state") != "done" else "is marked done and names no evidence"
            faults.append(f"note {n.get('id')} ({n.get('target', '')}{' at ' + str(n['time']) if n.get('time') is not None else ''}) {what}: \"{n.get('words', '')}\"")
    return Result(faults, "every note is done with evidence, or answered with a question")


def check_unchanged(run):
    spec = ["--changed", run.changed] if run.changed else []
    result = call("render_diff.py", lambda r: [r.kept, r.video, *spec, "--json", r.file("unchanged.json")], "unchanged.json")(run)
    result.detail = f"against {os.path.basename(run.kept)}" + (f", changed on purpose: {run.changed}" if run.changed else "") + f"; {result.detail}"
    return result


STYLE_NUMBERS = {
    "cuts_per_min": ("cuts a minute", lambda m, d: m["cuts_per_min"]),
    "median_shot": ("s median shot", lambda m, d: d[len(d) // 2]),
    "longest_shot": ("s longest shot", lambda m, d: d[-1]),
    "frozen_per_30s": ("s frozen in every 30", lambda m, d: m["frozen_per_30s"]),
    "last_third": ("of the cuts in the last third", lambda m, d: sum(c["t"] >= m["shots"][-1]["end"] * 2 / 3 for c in m["cuts"]) / max(1, len(m["cuts"]))),
    "final_shot": ("s final shot", lambda m, d: m["shots"][-1]["end"] - m["shots"][-1]["start"]),
    "motion": ("motion energy", lambda m, d: sum(m["motion_energy_by_second"]) / max(1, len(m["motion_energy_by_second"]))),
}


def check_style(run):
    lengths = sorted(s["end"] - s["start"] for s in run.frames["shots"])
    faults, seen = [], []
    for key, (low, high) in {k: v for k, v in (read_json(run.style, {}) or {}).items() if k in STYLE_NUMBERS}.items():
        unit, measure = STYLE_NUMBERS[key]
        value = measure(run.frames, lengths)
        seen.append(f"{value:.3g} {unit}")
        if not low <= value <= high:
            faults.append(f"{value:.3g} {unit}; the style runs {low:g} to {high:g}")
    return Result(faults, ", ".join(seen))


def other_copy(run):
    """(folder, version) of the newest other editbay on this machine, as version_check.py finds them; (None, None) without one."""
    found = {p: m["version"] for p, m in version_check.copies(run.config.get("checkouts")).items()}
    best = version_check.newest_of(found)
    return best, found.get(best)


def check_version(run):
    """The editbay that checks is the newest one here."""
    ours, (folder, theirs) = version(ROOT)[0], other_copy(run)
    newer = folder and version_check.number(theirs) > version_check.number(ours)
    return Result([f"editbay {ours} ran this check and {theirs} is at {folder}"] if newer else [], f"editbay {ours}")


def text_args(run, *more):
    """The text check as the build was laid out: the same project config, delivery profile and brand."""
    profile = ["--profile", run.profile_name] if run.own_profiles and not run.profile_how.startswith("first") else []
    return [run.hf, *(["--brand", run.brand] if run.brand else []), *(["--min", run.o.min] if run.o.min else []), *profile,
            *(["--config", run.config_path] if run.config_path else []), *more]


def caption_args(run):
    """How hf_scaffold groups the captions it burns: the frame's shape and the video's own caption options."""
    options = run.first("beats/captions.json")
    return ["--max-chars", 24 if run.info["height"] > run.info["width"] else 42, *(["--options", options] if options else [])] \
        if run.captions.endswith(".json") else []


def fix_captions(run):
    """A subtitle file is retimed. Burned captions are drawn from a word file: retime that, then build and render again."""
    out = run.captions if run.captions.endswith(".json") else os.path.splitext(run.captions)[0] + ".fixed.srt"
    retime = command("caption_sync.py", run.video, run.captions, *caption_args(run), "--heard", run.file("heard.json"), "--fix", out)
    if out != run.captions:
        return retime
    if not (run.hf and run.beats_path):
        return f"{retime}   then give each caption line in the composition its new time and render again"
    return " && ".join([retime, *rebuild(run, "captions", run.captions)])


def rebuild(run, name, words=None):
    """The commands that resolve the sheet, scaffold the composition again as it was, and render it beside this file."""
    words = words or (run.expected_how if "cap-line" in run.html and str(run.expected_how).endswith(".json") else None)
    media = [(flag, re.search(rf'<[^>]*\bid="{ident}"[^>]*\bsrc="([^"]+)"', run.html)) for flag, ident in
             (("--base", "base"), ("--screen", "screen"), ("--cutout", "cutout"), ("--audio", "mix"))]
    size = [re.search(rf'data-{side}="(\d+)"', run.html)[1] for side in ("width", "height")]
    options = run.first("beats/captions.json")
    named = re.search(r"/\* Inlined from ([^;]+);", run.html)
    css = run.first(f"beats/{named[1]}", f"*/{named[1]}", named[1]) if named else None
    sheet = run.first("beats/beats.json") or run.beats_path
    brand = run.brand or os.path.join(ROOT, "brands", "neutral.json")
    scaffold = command("hf_scaffold.py", "--beats", os.path.join(os.path.dirname(sheet), "beats.resolved.json"), "--brand", brand, "--out", run.hf,
                       "--size", "x".join(size), "--fps", (re.search(r'data-fps="(\d+)', run.html) or [0, 60])[1], *(["--captions", words] if words else []),
                       *(["--caption-options", options] if options else []), *(["--extra-css", css] if css else []), *(["--faces", run.face_map] if run.face_map else []),
                       *(x for flag, m in media if m for x in (flag, os.path.join(run.hf, *m[1].split("/")))))
    return [command("beats_check.py", sheet, "--brand", brand), scaffold,
            command("hf.py", "render", run.hf, "-o", variant(run.video, name), "--quality", "high")]


# --- the gates ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Gate:
    name: str
    when: Callable      # which videos have it
    tool: str           # counts once this file is in tools/
    check: Callable     # run -> Result
    fix: Callable       # run -> the next step, as a command wherever there is one


def edit(what):
    return lambda run: what


LIVE = {"editbay-version", "look", "request", "review-notes", "unchanged"}   # they read what is written between two runs
SHARED = {"av": {"av-qa", "voice", "mix-offset"}, "planned_words": {"voice", "words", "word-times"}, "texts": {"text", "caption-look"},
          "heard": {"words", "word-times", "captions"}}


# Gates that read the file, the plan, the delivery profile and the privacy patterns, and nothing else of the project.
ON_THE_FILE = {"av-qa", "loudness", "blank", "cut-frame", "spike", "stutter", "jitter", "hot-pixels", "planned-flashes", "seams", "leak"}


def basis(run):
    """Digests of what a measurement rests on. file: the bytes, the plan, the profile, the tools and the options. project: that and
    every file of the project."""
    aside = {"qa", "review", "deliver", "renders", "node_modules", "snapshots", "__pycache__"}
    digest = lambda *parts: hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()
    stats = lambda paths: sorted({(os.path.abspath(p), os.stat(p).st_size, os.stat(p).st_mtime_ns) for p in paths if isinstance(p, str) and os.path.isfile(p)})
    options = {k: v for k, v in vars(run.o).items() if k != "jobs"}
    alone = digest(run.digest, sorted((k, str(v)) for k, v in options.items()), run.planned, run.profile, run.mix, run.expected, run.composition_length,
                   stats([*run.patterns, run.mix, *(os.path.join(HERE, f) for f in os.listdir(HERE) if f.endswith(".py"))]))
    paths = [run.config_path, run.brand, run.style, run.faces, *options.values()]
    for folder, dirs, files in os.walk(run.root):
        dirs[:] = [d for d in dirs if d not in aside and not d.startswith(".")]
        paths += [os.path.join(folder, f) for f in files]
    return {"file": alone, "project": digest(alone, stats(paths), run.held_against())}


def rests_on(run, name):
    return run.resting["file" if name in ON_THE_FILE else "project"]


def measured_before(run, gates):
    """{gate: its row} of an earlier run, finished or stopped, for the gates that passed, whose evidence is there, and whose basis
    has not changed."""
    rows = [*((read_json(run.file("report.json"), {}) or {}).get("gates") or []), *(read_json(run.file("measured.json"), []) or [])]
    names = {g.name for g in gates} - LIVE
    return {r["gate"]: r for r in rows if r["gate"] in names and r["status"] == "PASS" and r.get("basis") == rests_on(run, r["gate"])
            and os.path.exists(run.file(r["evidence"]))}


def leak_step(run):
    """With no private words named only network addresses are looked for, and those stay up: the video is read 0.5 s apart, a long
    one up to 1 s. A still picture that suddenly changes is read at once either way."""
    return [] if run.patterns else ["--step", round(min(1.0, max(0.5, run.duration / 120)), 2)]


GATES = [
    Gate("editbay-version", lambda r: other_copy(r)[0], "version_check.py", check_version,
         lambda r: f"uv run {os.path.join(other_copy(r)[0], 'tools', 'verify_report.py')} {r.video}"),
    # the composition
    Gate("hyperframes-check", lambda r: r.hf, "hf.py", check_composition,
         lambda r: "fix the elements named above in index.html, then: " + command("hf.py", "check", r.hf, "--json", "--at-transitions")),
    Gate("text", lambda r: r.hf, "text_check.py", lambda r: outcome("text_check.py", *r.texts, "text.json"), text_step),
    Gate("debug-labels", lambda r: r.hf, "hf.py", check_debug_labels,
         edit("move ids, timecodes and notes out of the composition into a sheet in qa/, keyed by time, and render again")),
    Gate("preview", lambda r: r.hf, "render_diff.py",
         call("render_diff.py", lambda r: [r.video, "--stills", r.stills, "--json", r.file("preview.json")], "preview.json"),
         lambda r: "animate the wrapper of the element that stands still in the render (hyperframes-notes.md), render again"),
    # the file
    Gate("av-qa", lambda r: True, "av_qa.py", listed("av", "av-qa", "av_qa.json"),
         edit("fix the shot, join or export setting named above; a hold, fade, black or quiet that is meant goes in beats.json under \"planned\"")),
    Gate("loudness", lambda r: r.audio and r.profile["target_lufs"] is not None, "loudness.py",
         call("loudness.py", lambda r: [r.video, "--target", r.profile["target_lufs"], "--tp", r.profile["true_peak"], "--json", r.file("loudness.json")],
              "loudness.json"),
         lambda r: command("loudness.py", r.video, "--normalize", variant(r.video, "loud"), "--target", r.profile["target_lufs"], "--tp",
                           r.profile["true_peak"]) + f"   (target from the {r.profile_name} profile, {r.profile_how})"),
    Gate("blank", lambda r: True, "frame_metrics.py", listed("frames", "blank", "frames.json"),
         edit("put the scene's content back over those seconds, or carry the shot before it through them")),
    Gate("cut-frame", lambda r: True, "frame_metrics.py", listed("frames", "cut-frame", "frames.json"),
         edit("start the clip one frame early under the shot before it so its grade is ready, or render with the current HyperFrames")),
    Gate("spike", lambda r: True, "frame_metrics.py", listed("frames", "spike", "frames.json"),
         edit("render that frame again; a one-frame effect that is meant goes in beats.json under \"planned\" (kind flash, at its time)")),
    Gate("stutter", lambda r: True, "frame_metrics.py", listed("frames", "stutter", "frames.json"),
         edit("record that take again with the window on screen, or conform it to the project's frame rate, then: frame_metrics.py TAKE --gate stutter")),
    Gate("jitter", lambda r: True, "jitter.py",
         call("jitter.py", lambda r: [r.video, "--cuts", r.file("frames.json"), "--json", r.file("jitter.json")], "jitter.json"),
         edit("keep every sub-frame when the frame is accumulated and use one sample pattern for all frames, then render that shot at its final settings")),
    Gate("hot-pixels", lambda r: r.is_3d, "frame_metrics.py", listed("frames", "hot-pixels", "frames.json"),
         edit("clamp the brightest samples or raise the sample count in those shots, then render them again")),
    Gate("planned-flashes", lambda r: any(p["kind"] in ("flash", "insert", "punch") for p in r.planned), "frame_metrics.py",
         listed("frames", "flash", "frames.json"), edit("write the clip's start as frame/fps with six decimals, so it is not rounded past its frame")),
    Gate("seams", lambda r: any(p["kind"] == "seamless" for p in r.planned), "frame_metrics.py", listed("frames", "seam", "frames.json"),
         edit("open the second piece on the source frame that follows the first piece's last one")),
    Gate("beat-align", lambda r: r.grid and r.frames["cuts"], "beat_grid.py",
         call("beat_grid.py", lambda r: ["align", "--cuts", r.file("frames.json"), "--beats", r.grid, "--tolerance-ms",
                                         r.o.tolerance_ms or round(1000 / r.info["fps"] + 1.0, 1), *(["--half"] if r.o.half or r.half_beats() else [])]),
         edit("move the clip boundary to the beat; the music stays where it is")),
    Gate("style", lambda r: r.style, "frame_metrics.py", check_style, edit("recut toward the style's numbers")),
    # the sound against what should be heard
    Gate("voice", lambda r: r.expected and r.timed, "av_qa.py", listed("av", "voice", "av_qa.json"),
         lambda r: f"put the narration into the mix, then: {remux(r)}"),
    Gate("mix-offset", lambda r: r.mix, "av_qa.py", listed("av", "mix", "av_qa.json"), lambda r: remux(r)),
    Gate("words", lambda r: r.voiced, "transcript_diff.py", check_words,
         lambda r: (read_json(r.file("words.json"), {}) or {}).get("fix") or "listen at the times above and repair the cut or the take" if r.expected else
         f"write the intended words to {r.path('script.md')}, then: " + command("verify_report.py", r.video)),
    Gate("word-times", lambda r: r.voiced and r.expected and r.timed, "caption_sync.py",
         call("caption_sync.py", lambda r: [r.heard, r.planned_words, "--words", "--offset", r.voice_offset(), "--json", r.file("word_times.json")],
              "word_times.json"),
         lambda r: remux(r) if r.mix else "place the voice at its planned start in the composition and render again"),
    Gate("captions", lambda r: r.captions and r.audio, "caption_sync.py",
         call("caption_sync.py", lambda r: [r.video, r.captions, *caption_args(r), *(["--heard", r.heard] if r.voiced else []), "--json", r.file("captions.json")], "captions.json"), fix_captions),
    Gate("keep-edges", lambda r: r.edl, "keep_edges.py",
         call("keep_edges.py", lambda r: [r.edl, *(["--source", r.o.edl_source] if r.o.edl_source else []), "--json", r.file("keep_edges.json")],
              "keep_edges.json"),
         edit("plan the edge again (cut_plan.py), one word further out or in, and render the cut")),
    Gate("jump-joins", jump_list, "jump_cover.py", check_jumps, fix_jumps),
    Gate("cut-lock", lambda r: r.edl and r.lock, "cut_plan.py", check_lock,
         lambda r: "show the new cut to the person who accepted it, then: " + command("cut_plan.py", "--lock", r.edl, "--by", "NAME")),
    # what is on screen
    Gate("face-clear", lambda r: r.face_map and r.face_source, "face_clear.py", check_faces,
         fix_faces),
    Gate("closing-text", lambda r: r.closing, "closing_text.py",
         call("closing_text.py", lambda r: [r.video, *(x for text, _ in r.closing for x in ("--text", text)), "--json", r.file("closing.json")], "closing.json"),
         lambda r: "hold that text to the last frame of the sheet: the first command prints the number for its cue, the others build and render again: "
                   + (" && ".join(rebuild(r, "ending")) if r.hf and r.beats_path else command("beats_check.py", r.path("beats", "beats.json")))),
    Gate("caption-look", lambda r: r.hf and "cap-line" in r.html, "face_clear.py", check_caption_look,
         lambda r: " && ".join(rebuild(r, "captions", r.captions)) if r.beats_path and (r.captions or "").endswith(".json") else
         edit("put a solid backing under the captions and set them above the face, then render again")(r)),
    Gate("leak", lambda r: r.patterns or r.hf or not r.rendered, "leak_check.py",   # a game engine's own picture holds nobody's screen
         call("leak_check.py", lambda r: [r.video, *(x for p in r.patterns for x in ("--patterns", p)), *leak_step(r), "--json", r.file("leak.json")], "leak.json"),
         edit("cover those frames with the command leak_check prints, and check the new file")),
    Gate("end-card", lambda r: (read_json(r.brand, {}) or {}).get("end_card"), "end_card.py",
         call("end_card.py", lambda r: ["--check", r.video, "--brand", r.brand]),
         lambda r: command("end_card.py", r.video, variant(r.video, "card"), "--brand", r.brand)),
    Gate("disclosure", lambda r: r.hf and r.disclosure(), "hf.py", check_disclosure, edit("add the line where the brief places it and render again")),
    # the people it is for
    Gate("look", lambda r: True, "contact_sheet.py", check_look, fix_look),
    Gate("request", lambda r: "## The request" in r.brief, "edit_brief.py",
         call("edit_brief.py", lambda r: ["check", r.path("EDIT.md"), *(["--finished"] if os.path.basename(os.path.dirname(r.video)) == "deliver" else [])]),
         edit("do what each open row asks for and name its file in EDIT.md")),
    Gate("review-notes", lambda r: r.notes, "verify_report.py", check_notes,
         lambda r: f"make the change each note asks for, then set its state to done with the file or time that shows it, or give it a \"question\", in {r.notes}"),
    Gate("unchanged", lambda r: r.kept, "render_diff.py", check_unchanged,
         lambda r: command("render_diff.py", r.kept, r.video, "--changed", r.changed or "START:END", "--restore", variant(r.video, "restored"))),
]


def variant(path, word):
    stem, ext = os.path.splitext(path)
    return f"{stem}.{word}{ext}"


def remux(run):
    return command("remux_audio.py", run.video, run.mix or run.path("sound", "mix.wav"), "--out", variant(run.video, "synced"),
                   *(["--target", run.profile["target_lufs"], "--tp", run.profile["true_peak"]] if run.profile["target_lufs"] is not None else []))


def version(root):
    """(version, commit) of an editbay folder."""
    number = (read_json(os.path.join(root, ".claude-plugin", "plugin.json"), {}) or {}).get("version", "?")
    r = subprocess.run(["git", "-C", root, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, encoding="utf-8", errors="replace") \
        if os.path.exists(os.path.join(root, ".git")) and shutil.which("git") else None
    return number, r.stdout.strip() if r and r.returncode == 0 else ""


# --- run and report -------------------------------------------------------------------------------------------------

def measure(gate, run):
    try:
        return gate.check(run)
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
        return Result([f"{gate.tool} stopped before it measured anything: {e}"], broken=True)


def applies(gate, run):
    try:
        return bool(os.path.isfile(tool_path(gate.tool)) and gate.when(run))
    except RuntimeError:
        return True   # the measurement that decides it broke: the gate reports that


def sheets(run):
    """Makes the pictures of Run.pictures, a shot or a cut to a row."""
    shots, end = run.frames["shots"], 1 / run.info["fps"]
    steps = (0, .25, .5, .75, 1) if len(shots) <= 60 else (0, .5, 1)
    # A seek lands on the first frame at or after its time: ask just before, or the last frame of a shot is the next shot's first.
    times = [f"{max(0, s['start'] + (s['end'] - end - s['start']) * k - 0.1 * end):.4f}" for s in shots for k in steps]
    made = []
    for args in (["--at", ",".join(times), "--cols", len(steps), "--rows", ROWS, "--width", 320, "--prints", run.fresh("prints.json"), "--out", run.file("shots")],
                 ["--cuts", run.file("frames.json"), "--rows", ROWS, "--width", 320, "--out", run.file("cuts")] if run.frames["cuts"] else None):
        if args:
            _, text = run_tool("contact_sheet.py", run.video, *args)
            made += [line.strip() for line in text.splitlines() if line.strip().endswith(".jpg")]
    return made


def write_report(run, rows, pictures, editbay):
    failed = [r for r in rows if r["status"] == "FAIL"]
    verdict = "FAIL" if failed else "PASS"
    shots, look = run.frames["shots"], run.looked
    table = [{"shot": i, "start": s["start"], "end": s["end"], "shows": look.said.get(i, "")} for i, s in enumerate(shots, 1)]
    data = {"video": run.video, "sha256": run.digest, "verdict": verdict, "when": datetime.datetime.now().isoformat(timespec="seconds"),
            "editbay": {"version": editbay[0], "commit": editbay[1]}, "project": run.root, "profile": run.profile_name,
            "inputs": run.found(), "gates": rows, "sheets": pictures, "shots": len(shots), "shots_described": len(look.said),
            "shots_carried": len(look.carried), "shot_table": table}
    run.write("report.json", data)
    lines = [f"# QA report: {os.path.basename(run.video)}", "",
             f"**{verdict}**: " + (f"{len(failed)} of {len(rows)} gates found faults" if failed else f"{len(rows)} gates ran on this file and found nothing"), "",
             f"- sha256: {run.digest}", f"- editbay: {editbay[0]}{' ' + editbay[1] if editbay[1] else ''}", f"- when: {data['when']}",
             f"- profile: {run.profile_name} ({run.profile_how})", *(f"- {k}: {v}" for k, v in run.found().items()), ""]
    for r in failed:
        lines += [f"## {r['gate']}", "", *(f"- {f}" for f in r["faults"][:40]), "", f"Next: `{r['next']}`" if r["next"].startswith("uv ") else f"Next: {r['next']}", ""]
    lines += ["## Gates", "", "| gate | status | measured | evidence |", "|---|---|---|---|",
              *(f"| {r['gate']} | {r['status']} | {(r['faults'][0] if r['faults'] else r['measured']).replace('|', '/')[:200]} | {r['evidence']} |" for r in rows), "",
              "## Shots", "", f"{len(look.said)} of {len(shots)} are described in LOOK.md, {len(look.carried)} of them in the words of an earlier render. "
              f"Sheets: {', '.join(os.path.relpath(p, run.out) for p in pictures)}.", "",
              "| shot | from | to | shows |", "|---|---|---|---|", *(f"| {t['shot']} | {clock(t['start'])} | {clock(t['end'])} | {t['shows'].replace('|', '/')} |" for t in table), ""]
    with open(run.file("REPORT.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return verdict, failed


def output_folder(video, root, out):
    """qa/, or qa/<name>/ when qa/ already holds the report of another file."""
    if out:
        return os.path.abspath(out)
    base = os.path.join(root, "qa")
    other = (read_json(os.path.join(base, "report.json"), {}) or {}).get("video")
    return base if not other or os.path.abspath(other) == os.path.abspath(video) else os.path.join(base, os.path.splitext(os.path.basename(video))[0])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", nargs="?"); ap.add_argument("--render", help=argparse.SUPPRESS)
    ap.add_argument("--project"); ap.add_argument("--out", type=output_path); ap.add_argument("--config"); ap.add_argument("--profile")
    ap.add_argument("--size", help="WxH of this copy, for a preview or another cut-down of the profile's frame")
    ap.add_argument("--beats"); ap.add_argument("--hf-project"); ap.add_argument("--brand"); ap.add_argument("--min", type=float)
    ap.add_argument("--expected"); ap.add_argument("--heard"); ap.add_argument("--captions"); ap.add_argument("--mix")
    ap.add_argument("--edl"); ap.add_argument("--edl-source"); ap.add_argument("--grid"); ap.add_argument("--half", action="store_true")
    ap.add_argument("--tolerance-ms", type=float); ap.add_argument("--faces"); ap.add_argument("--source")
    ap.add_argument("--face-mode", choices=["diff", "detect", "area"]); ap.add_argument("--face-offset", type=float, default=0.0); ap.add_argument("--face-skip")
    ap.add_argument("--patterns"); ap.add_argument("--notes"); ap.add_argument("--style"); ap.add_argument("--expect-duration", type=float)
    ap.add_argument("--allow-black"); ap.add_argument("--allow-freeze"); ap.add_argument("--allow-silence")
    ap.add_argument("--against", help="the version this render repairs"); ap.add_argument("--changed", help="start:end ranges the repair touches")
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    video = a.video or a.render
    if not video or not os.path.isfile(video):
        ap.error(f"no such video: {video}" if video else "name the video")
    root = a.project or edit_project.find_root(video)
    run = Run(video, output_folder(video, root, a.out), a, root=root, config=a.config, profile=a.profile, hf=a.hf_project, beats=a.beats,
              brand=a.brand, expected=a.expected, captions=a.captions, mix=a.mix, edl=a.edl, grid=a.grid, faces=a.faces, patterns=a.patterns,
              notes=a.notes, style=a.style, black=a.allow_black, freeze=a.allow_freeze, silence=a.allow_silence, face_skip=a.face_skip)
    editbay = version(ROOT)
    began, clock_time = time.monotonic(), time.time()
    say = lambda text: print(f"[{clock(time.monotonic() - began)}] {text}", file=sys.stderr, flush=True)
    say(f"reading every frame of {os.path.basename(run.video)}")
    run.frames   # what the rest builds on, measured before the gates run side by side
    gates = [g for g in GATES if applies(g, run)]
    before = measured_before(run, gates)
    say(f"{len(gates)} gates, {len(before)} of them measured before")
    left = {g.name for g in gates} - set(before)
    for shared, readers in SHARED.items():
        if not readers & left or shared == "heard" and not (run.audio and any(g.name == "words" for g in gates)):
            continue
        try:
            getattr(run, shared)   # measured once, before several gates ask for it at the same time
        except RuntimeError:
            pass   # the gate that reads it reports it
    ended, writing = list(before.values()), threading.Lock()

    def one(gate):
        if gate.name in before:
            return before[gate.name]
        start = time.monotonic()
        r = measure(gate, run)
        row = {"gate": gate.name, "status": "FAIL" if r.faults else "PASS", "measured": r.detail, "faults": r.faults,
               "next": "" if not r.faults else gate.fix(run) if not r.broken else
               "the tool stopped, not the video. Do what its message says, then: " + command("verify_report.py", run.video),
               "evidence": r.evidence, "seconds": round(time.monotonic() - start, 1), "basis": rests_on(run, gate.name)}
        with writing:
            ended.append(row)
            run.write("measured.json", ended)
            say(f"{row['status']} {gate.name}, {row['seconds']:g} s")
        return row

    with ThreadPoolExecutor(max(1, a.jobs)) as pool:
        rows = list(pool.map(one, gates))
    pictures = run.pictures
    if not pictures:
        rows.append({"gate": "sheets", "status": "FAIL", "measured": "", "faults": ["the pictures of the shots were not made"],
                     "next": command("contact_sheet.py", run.video, "--every", 1, "--out", run.file("shots")), "evidence": ""})
    verdict, failed = write_report(run, rows, pictures, editbay)
    records.add(run.root, "check", sha256=run.digest, video=run.video, verdict=verdict, gates=len(rows), failed=[r["gate"] for r in failed],
                report=run.file("report.json"), began=clock_time, look=run.pages, against=run.held_against(), editbay=editbay[0], options={k: v for k, v in vars(a).items() if v not in (None, False) and k not in ("video", "jobs")})
    for r in rows:
        count = len(r["faults"])
        print(f"{r['status']} {r['gate']:18} " + (f"{count} fault{'s' * (count > 1)}" if count else r["measured"][:140]))
        for f in r["faults"][:6]:
            print(f"       {f}")
        if r["faults"]:
            print(f"  next {r['next']}")
    if before:
        print(f"{len(before)} gates were measured on these bytes before, with the same plan and tools")
    print(f"look: {', '.join(pictures)}")
    print(f"{verdict}: {len(rows) - len(failed)} of {len(rows)} gates found nothing. Report: {run.file('REPORT.md')}")
    if verdict == "PASS":
        run.write("last-pass.json", {"video": run.video, "sha256": run.digest})
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
