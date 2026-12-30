#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Find a render's project folder and everything in it that says what the render should be.

Import:  from edit_project import Project
CLI:     edit_project.py VIDEO        the folder, the delivery profile and every input found, as JSON

The folder is the nearest one above the video that holds EDIT.md, hf/, beats/, cut/, narration/ or script.md. Its layout is
the one in docs/DESIGN.md. A file is taken only when it fits the render: a composition of the same shape, words and captions
that end inside it, a mix of its length.

Facts of the edit come from the beat sheet, in seconds on the render's clock:
  "planned": [{"kind": "hold", "from": 38.0, "to": 42.5}, {"kind": "flash", "at": 4.2, "id": "snare 1"}]
Ranges: hold, black, fade, blank, silence, flicker (intended one-frame changes), stepped (animated at a low rate on purpose),
takeover (the face is covered on purpose). Moments: flash, insert, punch (each is checked in the file), seamless (a join
that must not show). A cue of kind "end-card" is a hold; "cover_face" and a "cover" are takeovers.

An input this search cannot find is named once: "check": {"mix": "audio/master.wav"} in the project's editbay.json
(`editbay set mix=audio/master.wav` writes it), and every later run has it. Paths are from the project folder.
"- Picture: rendered" in EDIT.md says that every picture comes out of a game engine or a 3D renderer; without it the picture
is captured: a screen, an app or a camera is in it.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import subprocess
import sys

import editbay_config
from records import sha256
from ffpin import FFPROBE

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MARKERS = ("EDIT.md", "hf", "beats", "cut", "narration", "script.md")
INPUTS = ("beats", "hf", "brand", "expected", "captions", "mix", "edl", "grid", "faces", "patterns", "notes", "style")   # what "check" may name


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, TypeError):
        return default


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except (OSError, TypeError):
        return ""


def probe(path):
    r = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s["codec_type"] == "video"), None)
    num, den = (v["r_frame_rate"] if v else "0/1").split("/")
    return {"width": v["width"] if v else 0, "height": v["height"] if v else 0, "fps": round(float(num) / float(den), 3),
            "duration": float(d.get("format", {}).get("duration") or 0), "audio": any(s["codec_type"] == "audio" for s in d.get("streams", []))}


def find_root(video):
    here = os.path.dirname(os.path.abspath(video))
    folder = here
    for _ in range(6):
        if any(os.path.exists(os.path.join(folder, m)) for m in MARKERS):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder or folder == os.path.expanduser("~"):
            break
        folder = parent
    return here


EXAMPLE = os.path.join(ROOT, "config", "config.example.json")


def words_of(path):
    """[(start, end, text)] of a word array or a faster-whisper transcript."""
    d = read_json(path)
    if isinstance(d, dict) and "segments" in d:
        return [(w[0], w[1], w[2].strip()) for s in d["segments"] for w in s.get("words") or []]
    if isinstance(d, list) and d and all(isinstance(w, dict) and {"text", "start", "end"} <= set(w) for w in d):
        return [(w["start"], w["end"], w["text"].strip()) for w in d]
    return []


def script_text(text):
    """The spoken lines of a script.md: headings, quotes, tables, cue labels and notes in brackets are not spoken."""
    text = re.sub(r"\A---\n.*?\n---\n|```.*?```|<!--.*?-->", "", text, flags=re.S)
    lines = [line for line in text.splitlines() if not re.match(r"\s*(#|>|\||---)", line)]
    return re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\](?!\()|[*_`]", " ", "\n".join(lines))).strip()


def spread(sentences, duration):
    """Words of [(start, end, text)] sentences, evenly over each one."""
    out = []
    for start, end, text in sentences:
        said = text.split()
        step = (end - start) / max(1, len(said))
        out += [(round(start + k * step, 3), round(start + (k + 1) * step, 3), w) for k, w in enumerate(said)]
    return [w for w in out if w[0] <= duration]


class Project:
    def __init__(self, video, root=None, config=None, profile=None, **given):
        self.video = os.path.abspath(video)
        self.root = os.path.abspath(root) if root else find_root(video)
        self.info = probe(video)
        self.duration, self.audio = self.info["duration"], self.info["audio"]
        self.config, self.config_path = editbay_config.load(config, self.root)
        self.own_profiles = bool(self.config.get("delivery_profiles"))
        if not self.own_profiles:
            self.config = {**self.config, "delivery_profiles": read_json(EXAMPLE)["delivery_profiles"]}
        self.brief = read_text(self.path("EDIT.md"))
        kept = {k: self.path(v) for k, v in (self.config.get("check") or {}).items() if k in INPUTS and v}
        lost = [f"{k}={v}" for k, v in kept.items() if not os.path.exists(v) and given.get(k) is None]
        if lost:
            sys.exit(f"editbay.json names inputs that are not there: {', '.join(lost)}. Name the file again: editbay set KEY=PATH")
        self.given = {**kept, **{k: v for k, v in given.items() if v is not None}}
        self.rendered = self._field("picture") == "rendered"
        self.beats_path = self.given.get("beats") or self.first("beats/beats.resolved.json", "beats/beats.json")
        self.beats = {**(read_json(self.path("beats", "beats.json"), {}) or {}), **(read_json(self.beats_path, {}) or {})}
        self.profile_name, self.profile, self.profile_how = self._profile(profile)
        self.hf = self.given.get("hf") or self._composition()
        self.html = read_text(os.path.join(self.hf, "index.html")) if self.hf else ""
        self.planned = self._planned()
        self.edl = self.given.get("edl") or self.first("cut/edl.json", "cut/*edl*.json", "cut/selects.json")
        self.lock = read_json(self.path("cut", "LOCK.json"))
        self.narration = self.given.get("narration") or self.first("narration/narration.json", "narration/*/narration.json")
        self.script = self.first("script.md", "narration/script.md", "*script*.md")
        self.expected, self.expected_how, self.timed = self._expected()
        self.grid = self.given.get("grid") or self._grid()
        self.mix = self.given.get("mix") or self._mix()
        self.brand = self.given.get("brand") or self._brand()
        self.captions = self.given.get("captions") or self._captions()
        named = self.given.get("patterns")
        self.patterns = [named] if named else [p for p in (self.first("privacy.txt"), self._configured("privacy_patterns")) if p]
        self.notes = self.given.get("notes") or self.first("review/notes.json")
        self.faces = self.given.get("faces") or self._from_beats("faces") or self.first("media/*.faces.json", "cut/*.faces.json")
        self.style = self.given.get("style") or self._style()

    # --- files -------------------------------------------------------------------------------------------------------

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def first(self, *patterns):
        for pattern in patterns:
            found = sorted(glob.glob(self.path(*pattern.split("/"))))
            if found:
                return found[0]
        return None

    def _configured(self, key):
        path = os.path.expanduser(self.config.get(key) or "")
        return path if path and os.path.isfile(path) else None

    def _from_beats(self, key):
        value = self.beats.get(key)
        path = os.path.normpath(os.path.join(os.path.dirname(self.beats_path), value)) if value and self.beats_path else None
        return path if path and os.path.isfile(path) else None

    def _fits(self, end):
        return 0 < end <= self.duration + 1.0

    def _line(self, name):
        """What the brief's own field says: `- Brand: neutral` or `- **Brand.** neutral`, never the creator's sentences."""
        m = re.search(rf"^[ \t]*[-*][ \t]+\**{name}\**[ \t]*[:.]\**[ \t]*(.*)$", self.brief, re.I | re.M)
        return m[1].strip() if m else ""

    def _field(self, name):
        m = re.match(r"[`\"]?([\w.-]+)", self._line(name))
        return m[1].strip(".") if m else None

    # --- what the render should be -------------------------------------------------------------------------------------

    def _profile(self, name):
        """The delivery profile: the one named (flag, the brief's field, the beat sheet, the brief), else the first of the
        render's shape. A frame no profile has, such as a square one, is held to its loudness alone."""
        profiles = {k: v for k, v in (self.config.get("delivery_profiles") or {}).items() if isinstance(v, dict)}

        def shape(p):
            if p.get("size"):
                return tuple(int(x) for x in p["size"].split("x"))
            return p.get("width", 0), p.get("height", 0)

        portrait = self.info["height"] > self.info["width"]
        same_way = [k for k, p in profiles.items() if (shape(p)[1] > shape(p)[0]) == portrait and all(shape(p))]
        if name and name not in profiles:
            sys.exit(f"verify_report: no delivery profile '{name}' in {self.config_path or EXAMPLE}; it has {', '.join(profiles) or 'none'}")
        how = "named on the command line"
        if not name:
            named_in = lambda text, among: [k for k in among if re.search(rf"(?<![\w-]){re.escape(k)}(?![\w-])", text or "", re.I)]
            field = self._line("delivery profile")
            if field and not named_in(field, profiles):
                sys.exit(f"verify_report: no delivery profile '{field}' in {self.config_path or EXAMPLE}; write one of these in EDIT.md: {', '.join(profiles)}")
            said = named_in(field, same_way) or named_in(self.beats.get("profile"), same_way) or named_in(self.brief, same_way)
            exact = [k for k in same_way if shape(profiles[k]) == (self.info["width"], self.info["height"])]
            alike = [k for k in same_way if abs(shape(profiles[k])[0] / shape(profiles[k])[1] - self.info["width"] / max(1, self.info["height"])) < 0.01]
            close = exact or alike or ([] if self.own_profiles else same_way)
            name, how = (said[0], "named in the brief or the beat sheet") if said else (close[0], "first of this shape in the config") if close else \
                (None, "no profile has this frame")
        p = profiles.get(name, {"target_lufs": -14, "true_peak": -1.0})
        if how.startswith("first") and not self.own_profiles:
            # Nobody chose this profile, so it supplies the loudness target; the file's own size and rate stand.
            p, how = {k: v for k, v in p.items() if k in ("target_lufs", "true_peak")}, "loudness from the example config"
        size = shape(p)
        return name, {"width": size[0], "height": size[1], "fps": p.get("fps"), "target_lufs": p.get("target_lufs", p.get("lufs")),
                      "true_peak": p.get("true_peak", -1.0), "max_seconds": p.get("max_seconds"), "max_mb": p.get("max_mb")}, how

    def _composition(self):
        """The HyperFrames project whose canvas has the render's shape."""
        mine = self.info["width"] / max(1, self.info["height"])
        for index in sorted(glob.glob(self.path("*", "index.html"))) + sorted(glob.glob(self.path("index.html"))):
            html = read_text(index)
            w, h = re.search(r'data-width="(\d+)"', html), re.search(r'data-height="(\d+)"', html)
            if "data-composition-id" in html and w and h and abs(int(w[1]) / int(h[1]) - mine) < 0.01:
                return os.path.dirname(index)
        return None

    def _planned(self):
        facts = [dict(p) for p in self.beats.get("planned") or [] if "kind" in p]
        for cue in self.beats.get("cues") or []:
            if "start" not in cue or "end" not in cue:
                continue
            if cue.get("kind") in ("end-card", "endcard"):
                facts.append({"kind": "hold", "from": cue["start"], "to": cue["end"], "id": cue.get("id")})
            if cue.get("cover_face") or cue.get("kind") in ("takeover", "cover"):
                facts.append({"kind": "takeover", "from": cue["start"], "to": cue["end"], "id": cue.get("id")})
        for kind, spec in (("black", self.given.get("black")), ("hold", self.given.get("freeze")), ("silence", self.given.get("silence")),
                           ("takeover", (self.given.get("face_skip") or "").replace("-", ":"))):
            facts += [{"kind": kind, "from": float(a), "to": float(b)} for a, b in
                      (part.split(":") for part in (spec or "").split(",") if part.strip())]
        return facts

    def voice_offset(self):
        """Where the voice track starts in the composition; 0 when the words are already on the render's clock."""
        for tag in re.findall(r"<audio\b[^>]*>", self.html):
            if re.search(r'src="[^"]*(narration|voice|vo[_.-])', tag, re.I):
                start = re.search(r'data-start="([\d.]+)"', tag)
                return float(start[1]) if start else 0.0
        return 0.0

    def _expected(self):
        """(words that should be heard, where they come from, whether their times count)."""
        candidates = [self.given.get("expected"), self._from_beats("words"), self.path("cut", "words.cut.json"),
                      *sorted(glob.glob(self.path("narration", "*words*.json")))]
        if not self.edl:
            candidates += sorted(glob.glob(self.path("transcript", "*words*.json")))
        for path in candidates:
            words = words_of(path) if path else []
            if words and (path == self.given.get("expected") or self._fits(words[-1][1])):
                return words, path, True
        sentences = [(s["start"], s["end"], s["text"]) for s in (read_json(self.narration, {}) or {}).get("sentences", [])
                     if {"start", "end", "text"} <= set(s)]
        if sentences:
            return spread(sentences, self.duration), self.narration, False
        text = script_text(read_text(self.script)) if self.script else ""
        return (spread([(0.0, self.duration, text)], self.duration), self.script, False) if text else ([], None, False)

    def _grid(self):
        """The beat grid, when the picture is cut to it: cues on beats, or a grid and no voice."""
        grid = self._from_beats("grid") or self.first("beats/grid.json", "sound/*.grid.json")
        cues = self.beats.get("cues") or []
        on_beats = any("beat" in c for c in cues) if cues else not self.expected
        return grid if grid and on_beats else None

    def half_beats(self):
        return any(float(c["beat"]) % 1 for c in self.beats.get("cues") or [] if isinstance(c.get("beat"), (int, float)))

    def _mix(self):
        for path in sorted(glob.glob(self.path("sound", "*mix*.wav"))):
            if abs(probe(path)["duration"] - self.duration) <= 0.5:
                return path
        return None

    def _brand(self):
        name = self._field("brand") or self.config.get("brand_default")
        own = self.first("BRAND.json", "brand.json")
        folders = [d.replace("<plugin>", ROOT) for d in self.config.get("brand_dirs") or ["~/.config/editbay/brands"]] + [os.path.join(ROOT, "brands")]
        named = [os.path.join(os.path.expanduser(d), f"{name}.json") for d in folders] if name else []
        return own or next((p for p in named if os.path.isfile(p)), None)

    def _captions(self):
        """The captions this project made: the words its composition draws, else the subtitle files it keeps in captions/, lists
        in deliver/manifest.json or names in EDIT.md. A subtitle file lying anywhere else is nobody's captions."""
        if self.timed and "cap-line" in self.html:
            return self.expected_how
        listed = [self.path("deliver", d.get("file") or "") for d in read_json(self.path("deliver", "manifest.json"), []) or []
                  if "captions_from" not in d]   # those deliver.py made from the words of an earlier cut
        named = [self.path(*re.split(r"[/\\\\]", f)) for f in re.findall(r"[\w./\\-]+\.(?:srt|vtt)\b", self.brief, re.I)]
        files = [p for p in dict.fromkeys([*glob.glob(self.path("captions", "*")), *listed, *named])
                 if p.lower().endswith((".srt", ".vtt")) and os.path.isfile(p)]
        for path in sorted(files, key=lambda p: (p.lower().endswith(".vtt"), -os.path.getmtime(p))):
            ends = re.findall(r"-->\s*(?:(\d+):)?(\d+):(\d+)[,.](\d+)", read_text(path))
            if ends and self._fits(int(ends[-1][0] or 0) * 3600 + int(ends[-1][1]) * 60 + int(ends[-1][2])):
                return path
        return None

    def _style(self):
        """The acceptance numbers of the style the brief names."""
        name = self._field("style")
        found = [self.path("style", "acceptance.json"), os.path.join(ROOT, "skills", name or "-", "acceptance.json"),
                 os.path.join(ROOT, "skills", f"style-{name}", "acceptance.json")]
        return next((p for p in found if os.path.isfile(p)), None)

    def disclosure(self):
        """The voice disclosure, when the brief, the brand or the voice's own rules (narration.json) put it on screen."""
        brand = (read_json(self.brand, {}) or {}).get("voice") or {}
        line = re.search(r"disclosure\W*(.{0,300})", self.brief, re.I | re.S)
        rules = (read_json(self.narration, {}) or {}).get("disclosure") or {}
        rules = {"default": {"text": rules}} if isinstance(rules, str) else rules
        shown = next((r for r in rules.values() if r.get("placement") == "screen"), None)
        on_screen = shown or brand.get("disclosure_on_screen") or (line and re.search(r"on[ -]screen|on the end card", line[1].split("\n\n")[0], re.I))
        if not on_screen:
            return None
        quoted = re.search(r"[\"“]([^\"”]{12,})[\"”]", line[1], re.S) if line else None
        said = (shown or rules.get("default") or {}).get("text")
        text = quoted[1] if quoted else brand.get("disclosure") or said
        return re.sub(r"\s+", " ", text).strip() if text else None

    def held_against(self):
        """A digest of what this render is checked against: a check stands while these are what they were. The creator's notes are not
        among them, because they ask for another render."""
        def content(path):
            size = os.path.getsize(path)
            return [size, sha256(path) if size < 20_000_000 else os.stat(path).st_mtime_ns]
        files = {k: v for k, v in {"beats": self.beats_path, "edl": self.edl, "narration": self.narration, "script": self.script, "expected": self.expected_how,
                                   "grid": self.grid, "mix": self.mix, "brand": self.brand, "captions": self.captions, "faces": self.faces,
                                   "style": self.style, **{f"patterns {n}": p for n, p in enumerate(self.patterns)}}.items() if v and os.path.isfile(v)}
        facts = [{k: content(v) for k, v in files.items()}, self.planned, self.profile, self.rendered, self.lock]
        return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()

    def found(self):
        """What was found, for the report."""
        rows = {"composition": self.hf, "beat sheet": self.beats_path, "cut list": self.edl, "spoken words": self.expected_how,
                "captions": self.captions, "beat grid": self.grid, "mix": self.mix, "faces": self.faces, "brand": self.brand,
                "privacy patterns": self.patterns, "review notes": self.notes, "style numbers": self.style}
        short = lambda v: os.path.relpath(v, self.root) if str(v).startswith(self.root) else v
        return {k: ", ".join(map(short, v)) if isinstance(v, list) else short(v) for k, v in rows.items() if v}


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__)
    p = Project(sys.argv[1])
    print(json.dumps({"folder": p.root, "profile": p.profile_name, "profile_from": p.profile_how, **p.profile, "found": p.found(),
                      "planned": p.planned}, indent=1))
