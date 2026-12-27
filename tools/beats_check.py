#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-caption-groups>=1.1.0", "uppercut-contact-sheet>=1.1.0"]  # the second only for --shown
# ///
"""Resolve a beat sheet into exact times and check it before anything is built.

A cue says what appears, where, and why, anchored to a spoken phrase ("when I say Fable 5.1") or a musical beat.
This turns anchors into seconds, checks the plan against the brand and the footage, and writes the artefacts the
build and the verifier use.

Usage:
  beats_check.py beats/beats.json [--out beats/] [--brand brands/x.json] [--open-loops beats/OPEN-LOOPS.json] [--strict]
                 [--in hf/index.html [--window A:B]]     every approved cue (in that window) is in the built composition
                 [--shown renders/review.mp4 --shown-out qa/shown.jpg]   one picture per cue beside the words said over it
beats.json:
  {"timeline": "cut", "words": "../cut/words.cut.json", "grid": null, "fps": 60, "duration": 42.0,
   "faces": "../media/talk.faces.json", "min_read": 2.5, "size": "1080x1920",
   "sources": {"S1": {"says": "up to 8x faster on long files", "from": "https://example.com/notes", "checked": "2026-12-20"}},
   "cues": [
     {"id": "C01", "anchor": "Fable 5.1", "occurrence": 1, "offset": -0.15, "hold": 2.5,
      "kind": "side-card", "zone": "left", "content": {"title": "Fable 5.1"}, "why": "he points left here"},
     {"id": "C02", "anchor": "best outputs ever", "until": "ever", "kind": "word-highlight", "zone": "bottom"},
     {"id": "C03", "beat": 16, "hold_beats": 4, "kind": "title", "zone": "center", "content": {"title": "..."}},
     {"id": "C04", "anchor": "faster", "hold": 3, "kind": "side-card", "zone": "right", "source": "S1",
      "content": {"title": "Up to 8x faster"}, "why": "the claim, with its number"}
   ]}
  edl: with "words" on the source's own clock, the cut list that places them; a re-cut then moves every cue.
  anchor: a phrase in the words (case/punctuation-insensitive); offset shifts the start. A phrase said more than once
    needs occurrence (the Nth), or a longer anchor.
  gesture: {"at": 33.83} or {"file": "media/bob.gestures.json", "kind": "lowest", "n": 1} (faces.py --gesture): the cue
    lands on the extreme of a movement in the footage; with a grid, its distance to the nearest beat is printed.
  hold_min: the least time on screen, whatever ends the cue (text_check.py --dwell --fix --beats writes it).
  until: end the cue at the end of this phrase (searched after the anchor) instead of a fixed hold.
  until_start: end the cue where this phrase starts (hold a scene until the next beat takes over; no empty gap).
  beat / hold_beats: music-led cues on grid.json beats (bar b, beat k -> index (b-1)*4 + k-1); half-beats like
  24.5 are interpolated on the grid.
  zone: left | right | top | bottom | center | full | pip-tl | pip-tr | pip-bl | pip-br.
  overlay_of: id of a cue this one deliberately layers on (a highlight over a rail): no shared-zone warning.
  source: a key of "sources", or {"says", "from"} itself, or a list. Every number and name on screen must be in the
    words its source says, with the qualifier the source gives it ("up to", "about"). When "from" is a file in the
    project, "says" must be in that file. "retired_claims" lists wording that must appear in no cue and no spoken line.
  status: proposed | approved | rejected, the creator's verdict. Rejected cues leave the build; BEATS.md lists the rest.
  key_second: the second inside content.src when the named thing happens; the clip is placed so it lands on the anchor.
  fill: loop, for a clip shorter than its cue (the scaffold repeats it).
Read time: text with N words is up for at least 0.3 s a word and never under 1 s; a card with contact details or a call to
  action (role "cta" or "ident", or found in its text) for at least 5 s; under the brand's min_read is a warning.
  "flash": true is a hit of one to three words and needs 0.2 s.
Footage: a clip or picture under a full-frame card is seen for at least 1 s, and never flashes for under 0.5 s beside it.
The end: a cue that runs past the piece, or leaves before its last frame when the piece ends on it (the request in EDIT.md says
  what to end on, or the cue is up in the last second), is an error with the hold that fixes it.
Portrait pieces ("size" or "profile"): no stretch over 2.5 s without a cue ("max_gap" sets another number).
  kind "punch-in": hides a jump in the cut. The footage is "scale" times larger (1.12 unless set) from "at" for "hold" seconds;
    cut/JUMPS.json holds one for every jump, ready to paste. kind "cover" does it with content.src over the whole frame.
  kind "sfx": a sound-only cue (its "sfx" names the sound); no element, no motion assertion.
Writes: beats.resolved.json, BEATS.md (table + per-zone timeline), <name>.motion.json (hyperframes check sidecar:
each cue appears by its start + 0.5 s, stays in frame, and keeps its order).
Exit 1 on errors (an anchor not found, a cue outside the piece); warnings are printed and listed in BEATS.md.
When OPEN-LOOPS.json is present, every question needs a payoff more than 2 seconds after its setup; an absent or
too-early payoff is an error.
"""
import argparse, difflib, html, json, os, re, subprocess, sys, textwrap

import captions, safe_zone
from closing_text import asked, cue_texts, last_cues, plain
from output_path import output_path

TEXT_KINDS = {"title", "side-card", "lower-third", "bullet", "word-highlight", "caption-slam", "label", "quote", "step",
              "takeover"}
FOOTAGE_KINDS = {"image-panel", "footage", "screen-card", "lift", "cover"}
UNDRAWN_KINDS = {"sfx", "punch-in"}  # a sound, a scale on the footage: nothing on the page has the cue's id
PERSISTENT_KINDS = {"brand-bug", "now-playing"} | UNDRAWN_KINDS
VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv", ".m4v")
SECONDS_PER_WORD, MIN_TEXT, CONTACT_HOLD, FLASH_HOLD = 0.3, 1.0, 5.0, 0.2
FOOTAGE_MIN, FOOTAGE_FLASH, PORTRAIT_GAP, RETURN_WINDOW, STILL_MAX = 1.0, 0.5, 2.5, 60.0, 30.0
ZONE_BOX = {"left": [0, 0, .38, 1], "right": [.62, 0, 1, 1], "top": [0, 0, 1, .22], "bottom": [0, .74, 1, 1],
            "center": [.25, .2, .75, .8], "full": [0, 0, 1, 1], "pip-tl": [0, 0, .3, .3], "pip-tr": [.7, 0, 1, .3],
            "pip-bl": [0, .7, .3, 1], "pip-br": [.7, .7, 1, 1]}


def norm(w):
    return re.sub(r"[^a-z0-9.']", "", w.lower().replace("-", "")).strip(".")


def load_words(path, edl=None):
    return [(w["start"], w["end"], w["text"]) for w in captions.load_words(path, edl)]


def hits_of(words, phrase):
    toks, keys = [norm(t) for t in phrase.split() if norm(t)], [norm(w[2]) for w in words]
    return [words[i][0] for i in range(len(keys) - len(toks) + 1) if toks and keys[i:i + len(toks)] == toks]


def find(words, phrase, occurrence=1, after=0.0):
    toks = [norm(t) for t in phrase.split() if norm(t)]
    keys = [norm(w[2]) for w in words]
    hits = [i for i in range(len(keys) - len(toks) + 1) if keys[i:i + len(toks)] == toks and words[i][0] >= after - 1e-6]
    if len(hits) >= occurrence:
        i = hits[occurrence - 1]
        return words[i][0], words[i + len(toks) - 1][1], None
    joined = [" ".join(keys[i:i + len(toks)]) for i in range(len(keys))]
    near = difflib.get_close_matches(" ".join(toks), joined, n=3, cutoff=0.5)
    return None, None, near


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# ---- what a cue says on screen

def word_count(texts):
    return sum(len(re.findall(r"\S*\w\S*", t)) for t in texts)


CONTACT = re.compile(r"\S+@\S+\.\w+|(?<!\w)@\w{2,}|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|io|ai|dev|app|co|tv|me|gg|xyz|pw)\b(?:/\S*)?", re.I)
ACTION = re.compile(r"\b(subscribe|follow|comment|sign up|download|book|visit|join|get started|call|message|link in)\b", re.I)


def is_contact_card(cue):
    text = " ".join(cue_texts(cue))
    found = len(CONTACT.findall(text))
    return cue.get("role") in ("cta", "ident") or found >= 2 or (found == 1 and bool(ACTION.search(text)))


def hold_needed(cue):
    """Seconds this cue's own text has to be up. 0 for a cue that writes none (a highlight follows the voice)."""
    if cue.get("kind") == "custom" and not cue.get("role"):
        return 0.0  # staged text: text_check.py --dwell measures each line of it
    words = word_count(cue_texts(cue))
    if not words:
        return 0.0
    if cue.get("flash") and words <= 3:
        return FLASH_HOLD
    return max(CONTACT_HOLD if is_contact_card(cue) else MIN_TEXT, round(SECONDS_PER_WORD * words, 2))


def slogan(text):
    """A heading made of two or more clipped sentences ("Make the cut. Keep the proof.")."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", str(text).strip()) if p]
    return len(parts) >= 2 and all(p[-1] in ".!?" and len(p.split()) <= 4 for p in parts)


# ---- numbers and names against their source

NUMBER = re.compile(r"(?<![\w.])([$€£]?)(\d[\d,]*(?:\.\d+)?)\s?(%|×|x\b|k\b|m\b|bn?\b|million\b|billion\b)?", re.I)
QUALIFIERS = [("up to", "as much as", "at most", "max"), ("about", "around", "roughly", "approximately", "~", "nearly", "almost", "some"),
              ("over", "more than", "at least", "+"), ("under", "less than", "below"), ("from", "starting at", "as low as")]
ORDER = re.compile(r"\s*(?:\d{1,2}[.):]\s|(?:step|part|round|chapter|take)\s\d{1,2}\b)", re.I)
UNIT = {"×": "x", "million": "m", "billion": "b", "bn": "b"}


def numbers(text):
    """[(currency, value, unit, the words just before it, the character after it, as written)]"""
    out = []
    order = ORDER.match(text)  # "2. Record it", "Step 2": this video's own order, not a claim
    for m in NUMBER.finditer(text, order.end() if order else 0):
        unit = (m.group(3) or "").lower()
        before = " ".join(re.findall(r"[\w~]+", text[:m.start()].lower())[-3:])
        out.append((m.group(1), m.group(2).replace(",", ""), UNIT.get(unit, unit), before, text[m.end():m.end() + 1], m.group(0).strip()))
    return out


def qualifier(before, after):
    for group in QUALIFIERS:
        for q in group:
            if q == "+" and after == "+" or q == "~" and before.endswith("~") or re.search(rf"\b{re.escape(q)}( \w+)?$", before):
                return group
    return None


def as_numerals(text):
    return " ".join(w["text"] for w in captions.numerals([{"text": t, "start": 0, "end": 0} for t in text.split()]))


def registry_names():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "branded-logos", "assets", "brands.json")
    if not os.path.isfile(path):
        return []
    brands = json.load(open(path, encoding="utf-8"))["brands"]
    return [b["name"] for b in brands if not b.get("common_word") and b["name"].lower() not in b.get("common_aliases", [])]


def names(text, registry):
    """Proper names in a line: registry brands, words with inner capitals or digits, and capitalised words inside a sentence."""
    found = [n for n in registry if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text)]
    tokens = [t.strip("\"“”'’(),.?!:;") for t in text.split()]
    long = [t for t in tokens if len(t) > 3 and t[0].isalpha()]
    title_case = len(tokens) > 1 and sum(t[0].isupper() for t in long) > len(long) / 2
    starts = {0, next((i for i, t in enumerate(tokens) if re.search(r"[^\W\d]", t)), 0)} | {i + 1 for i, t in enumerate(text.split()) if re.search(r"[.?!:]$", t)}
    for i, t in enumerate(tokens):
        inner = re.fullmatch(r"[A-Z][a-z]+[A-Z]\w*|[a-z]+[A-Z]\w+|[A-Z]{2,}-\d[\w.]*", t)
        plain = re.fullmatch(r"[A-Z][a-z]{2,}", t) and i not in starts and not title_case
        if (inner or plain) and not any(t in n for n in found):
            found.append(t)
    return found


def cue_sources(cue, sheet):
    """The cue's sources as [{says, from}], and what is wrong with them."""
    table, out, problems = sheet.get("sources") or {}, [], []
    given = cue.get("source") or []
    for s in given if isinstance(given, list) else [given]:
        entry = table.get(s) if isinstance(s, str) else s
        if not entry or not str(entry.get("says") or "").strip() or not str(entry.get("from") or "").strip():
            problems.append(f"source {json.dumps(s, ensure_ascii=False)} needs \"says\" (its exact words) and \"from\" (a link or a file)")
            continue
        out.append(entry)
    return out, problems


def check_facts(texts, sources, registry, own_names=()):
    """What on these lines the sources do not say: [(what, why)]."""
    said = [(s, as_numerals(str(s["says"]))) for s in sources]
    known = [(n, s["says"]) for s, text in said for n in numbers(text) + numbers(str(s["says"]))]
    plain = " ".join(re.sub(r"\s+", " ", str(s["says"])).lower() for s in sources)
    missing = []
    for text in texts:
        for currency, value, unit, before, after, written in numbers(text):
            same = [(k, says) for k, says in known if k[1] == value and (not unit or k[2] == unit) and (not currency or k[0] == currency)]
            if not same:
                missing.append((written, "no source says it"))
                continue
            wanted = [qualifier(k[3], k[4]) for k, _ in same]
            if all(wanted) and qualifier(before, after) not in wanted:
                missing.append((written, f"the source says \"{same[0][1]}\"; keep \"{next(q for q in wanted[0] if re.search(re.escape(q), same[0][1].lower()) or q == wanted[0][0])}\""))
        for name in names(text, registry):
            if name.lower() not in plain and not any(name.lower() in o.lower() for o in own_names if o):
                missing.append((name, "no source names it"))
    return list(dict.fromkeys(missing))


def check_source_files(sheet, cues, base):
    """A source that points at a project file has to be in that file."""
    problems, seen = [], set()
    for cue in cues:
        for s in cue_sources(cue, sheet)[0]:
            path = os.path.join(base, s["from"].split("#")[0])
            if (s["from"], s["says"]) in seen or not os.path.isfile(path) or path.lower().endswith((".pdf", ".png", ".jpg", ".mp4")):
                continue
            seen.add((s["from"], s["says"]))
            flat = lambda t: re.sub(r"\s+", " ", t).lower()
            if flat(s["says"]) not in flat(open(path, encoding="utf-8", errors="replace").read()):
                problems.append(f"{cue['id']}: {s['from']} does not contain \"{s['says']}\"")
    return problems


# ---- time on screen

def uncovered(span, covers):
    """The parts of span=(start, end) that no cover hides."""
    left = [span]
    for lo, hi in sorted(covers):
        left = [p for s, e in left for p in ((s, min(e, lo)), (max(s, hi), e)) if p[1] - p[0] > 1e-6]
    return left


def end_at(cue, resolved, end, grid=None):
    """The change to the sheet that makes this cue end at `end`."""
    room, need = end - resolved["start"], hold_needed(resolved)
    if room < need - 1e-6:
        return f"start it by {max(end - need, 0):.2f}s, or set the sheet's \"duration\" to {resolved['start'] + need:.2f}"
    if "beat" in cue:
        beats = [b["t"] if isinstance(b, dict) else b for b in grid["beats"]]
        return f"set \"hold_beats\": {room / (grid.get('seconds_per_beat') or beats[1] - beats[0]):.4g}"
    if "until" in cue or "until_start" in cue:
        return f"set \"tail\": {cue.get('tail', 0.4 if 'until' in cue else -0.05) + end - resolved['end']:.2f}"
    return f"set \"hold\": {room:.4g}" + (f" and \"hold_min\": {room:.4g}" if cue.get("hold_min", 0) > room else "")


def check_closing(cues, brief, duration, fps, grid=None):
    """What the piece ends on stays up to its last frame."""
    ends, texts = asked(brief)
    closing = [c for c in last_cues(cues, duration, ends) if cue_texts(c) and not c.get("flash")]
    problems = [f"{c['id']}: leaves at {c['end']:.2f}s, before the last frame ({duration:g}s), and the piece ends on it: {end_at(c, c, duration, grid)}"
                for c in closing if c["end"] < duration - 1.5 / fps]
    shown = plain(" ".join(t for c in closing for t in cue_texts(c)))
    return problems + [f"the request ends on \"{t}\" and no cue shows it at the end: add one with that text that holds to {duration:g}s"
                       for t in texts if plain(t) not in shown]


def is_opaque_full(cue):
    return cue.get("zone") == "full" and (cue.get("opaque") or cue.get("kind") == "takeover" or cue.get("kind") in FOOTAGE_KINDS)


def check_cover(cues):
    """cues in drawing order (a later one is on top): footage and text a full-frame cue hides."""
    problems = []
    for i, c in enumerate(cues):
        over = [q for q in cues[i + 1:] if is_opaque_full(q) and q["start"] < c["end"] and c["start"] < q["end"]]
        need = FOOTAGE_MIN if c.get("kind") in FOOTAGE_KINDS else hold_needed(c)
        if not over or not need or c.get("kind") in PERSISTENT_KINDS:
            continue
        seen = uncovered((c["start"], c["end"]), [(q["start"], q["end"]) for q in over])
        top, best = over[0], max((e - s for s, e in seen), default=0.0)
        if best < need - 1e-6:
            problems.append(f"{c['id']}: seen for {best:.2f}s under the full-frame {top['id']} ({top['start']:.2f}-{top['end']:.2f}s); "
                            f"it needs {need:g}s: end {c['id']} at {top['start']:.2f}s and start it by {max(top['start'] - need, 0):.2f}s, "
                            f"or start {top['id']} at {c['start'] + need:.2f}s")
            continue
        for s, e in seen:
            if e - s < FOOTAGE_FLASH - 1e-6:
                edge = f"end {c['id']} at {top['start']:.2f}s" if s >= top["end"] - 1e-6 else f"start {top['id']} at {s:.2f}s"
                problems.append(f"{c['id']}: flashes for {e - s:.2f}s at {s:.2f}s beside {top['id']}; {edge}")
    return problems


def check_gaps(cues, duration, max_gap, words):
    shown = [(c["start"], c["end"]) for c in cues if c.get("kind") not in PERSISTENT_KINDS]
    problems = []
    for s, e in uncovered((0.0, duration), shown):
        if e - s > max_gap + 1e-6:
            said = " ".join(w[2] for w in words if s <= w[0] < e)
            problems.append(f"nothing on screen from {s:.2f}s to {e:.2f}s ({e - s:.1f}s; the most is {max_gap:g}s); show what is said there"
                            + (f": \"{said[:90]}\"" if said else ""))
    return problems


def check_returns(cues):
    """The same picture coming back within a minute without a word that calls for it."""
    problems, last = [], {}
    for i, c in enumerate(cues):
        src = (c.get("content") or {}).get("src")
        if not src:
            continue
        before = last.get(src)
        between = before is not None and any(q["start"] >= cues[before]["end"] - 0.05 and q["end"] <= c["start"] + 0.05
                                             and q.get("kind") not in PERSISTENT_KINDS for q in cues[before + 1:i])
        if between and c["start"] - cues[before]["end"] < RETURN_WINDOW and "anchor" not in c:
            problems.append(f"{c['id']}: {os.path.basename(src)} returns {c['start'] - cues[before]['end']:.0f}s after {cues[before]['id']}; "
                            f"anchor it to the words that call it back, or hold {cues[before]['id']} instead")
        last[src] = i
    return problems


def clip_seconds(path):
    from ffpin import FFPROBE
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration:format=duration",
                          "-of", "json", path], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    d = json.loads(out)
    return float(d["streams"][0].get("duration") or d["format"]["duration"])


def check_clips(cues, base, seconds=None):
    errors, warnings = [], []
    for c in cues:
        ct = c.get("content") or {}
        for key in ("src", "icon"):
            if ct.get(key) and not re.match(r"[a-z]+://|data:", ct[key]) and not os.path.isfile(os.path.join(base, ct[key])):
                errors.append(f"{c['id']}: {ct[key]} is not there, looked in {base}")
        if c.get("kind") == "cover" and not ct.get("src"):
            errors.append(f"{c['id']}: a cover shows something: set content.src to a clip or picture of what is said there")
        src = os.path.join(base, ct["src"]) if ct.get("src") else None
        length = c["end"] - c["start"]
        if src and not src.lower().endswith(VIDEO_EXT) and length > STILL_MAX:
            warnings.append(f"{c['id']}: one still for {length:.0f}s; reveal it in steps, or change it every {STILL_MAX:g}s")
        if not src or not src.lower().endswith(VIDEO_EXT) or not os.path.isfile(src):
            continue
        has = (seconds or clip_seconds)(src)
        left = has - float(ct.get("media_start", 0))
        ct["clip_seconds"] = round(has, 3)
        if left < length - 0.05 and c.get("fill", ct.get("fill")) != "loop":
            errors.append(f"{c['id']}: {ct['src']} has {left:.2f}s of picture for a {length:.2f}s cue and would freeze for "
                          f"{length - left:.2f}s; set \"hold\": {left:.2f}, \"fill\": \"loop\", or a longer clip")
    return errors, warnings


def check_built(cues, page, window=None):
    """Every cue the creator approved, and in the window, is in the built page at its time."""
    doc = open(page, encoding="utf-8").read()
    lo, hi = window or (0.0, float("inf"))
    problems = []
    for c in cues:
        if c.get("status") != "approved" or c.get("kind") in UNDRAWN_KINDS or c["end"] <= lo or c["start"] >= hi:
            continue
        ident = c.get("selector", f"#{c['id']}").lstrip("#")
        tag = re.search(rf"<[^>]*\bid=[\"']{re.escape(ident)}[\"'][^>]*>", doc)
        where = f"{c['start']:.2f}-{c['end']:.2f}s"
        if not tag:
            problems.append(f"{c['id']}: approved for {where} and not in {page}; rerun hf_scaffold.py from beats.resolved.json, or add #{ident}")
            continue
        s = re.search(r"\bdata-start=[\"']([\d.]+)", tag.group(0)); d = re.search(r"\bdata-duration=[\"']([\d.]+)", tag.group(0))
        if s and d and not (float(s.group(1)) < c["end"] and c["start"] < float(s.group(1)) + float(d.group(1))):
            problems.append(f"{c['id']}: approved for {where}; the page shows it at {s.group(1)}s")
    return problems


def shown_sheet(video, cues, words, out, width=360, cols=4):
    """A said-versus-shown sheet: each cue's picture at its middle, over the words spoken while it is up."""
    from PIL import Image, ImageDraw
    import ffpin  # noqa: F401  (puts the pinned ffmpeg first on PATH)
    from uppercut_contact_sheet import format_time, grab_frame, load_font, probe_duration, probe_fps
    dur, fps = probe_duration(video), probe_fps(video)
    face, tiles = load_font(16), []
    for c in (c for c in cues if c.get("kind") not in PERSISTENT_KINDS):
        t = min((c["start"] + c["end"]) / 2, dur - 1 / fps)
        said = " ".join(w[2] for w in words if w[1] > c["start"] and w[0] < c["end"]) or "(no words)"
        tiles.append((grab_frame(video, t, width).convert("RGB"), [f"{c['id']}  {format_time(t)}"] + textwrap.wrap(said, width // 9)[:4]))
    h = max(im.height for im, _ in tiles)
    step_x, step_y = width + 6, h + 5 * 20 + 14
    canvas = Image.new("RGB", (cols * step_x + 6, (len(tiles) + cols - 1) // cols * step_y + 6), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    for i, (im, text) in enumerate(tiles):
        x, y = 6 + i % cols * step_x, 6 + i // cols * step_y
        canvas.paste(im, (x, y))
        draw.multiline_text((x + 2, y + h + 4), "\n".join(text), font=face, fill=(0, 0, 0), spacing=4)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    canvas.save(out, quality=88)
    return out


def gesture_time(spec, base):
    if "at" in spec:
        return float(spec["at"])
    data = json.load(open(os.path.join(base, spec["file"]), encoding="utf-8"))
    found = [x for x in data["extremes"] if x["kind"] == spec.get("kind", x["kind"])]
    n = int(spec.get("n", 1))
    if len(found) < n:
        raise ValueError(f"{spec['file']} has {len(found)} \"{spec.get('kind')}\" extremes, not {n}")
    return float(found[n - 1]["t"])


def check_open_loops(path, duration):
    """Validate the small, explicit curiosity ledger before motion work starts."""
    if not path:
        return [], []
    data = json.load(open(path, encoding="utf-8"))
    loops = data if isinstance(data, list) else data.get("loops")
    if not isinstance(loops, list):
        return [f"open loops: {path} must be a list or an object with a 'loops' list"], []
    errors, rows = [], []
    for i, loop in enumerate(loops, 1):
        label = (loop.get("id") or f"loop {i}") if isinstance(loop, dict) else f"loop {i}"
        if not isinstance(loop, dict):
            errors.append(f"{label}: entry must be an object")
            continue
        question = str(loop.get("question") or "").strip()
        if not question:
            errors.append(f"{label}: question is required")
        try:
            setup = float(loop["setup_time"])
        except (KeyError, TypeError, ValueError):
            errors.append(f"{label}: setup_time must be numeric")
            continue
        if "payoff_time" not in loop or loop.get("payoff_time") is None:
            errors.append(f"{label}: payoff_time is required (an open loop cannot remain unpaid)")
            continue
        try:
            payoff = float(loop["payoff_time"])
        except (TypeError, ValueError):
            errors.append(f"{label}: payoff_time must be numeric")
            continue
        if setup < 0 or setup > duration:
            errors.append(f"{label}: setup_time {setup:g}s is outside the {duration:g}s piece")
        if payoff < 0 or payoff > duration:
            errors.append(f"{label}: payoff_time {payoff:g}s is outside the {duration:g}s piece")
        if payoff - setup <= 2.0:
            errors.append(f"{label}: payoff must be more than 2s after setup ({setup:g}s -> {payoff:g}s)")
        rows.append((label, question, setup, payoff))
    return errors, rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("beats"); ap.add_argument("--out", type=output_path); ap.add_argument("--brand"); ap.add_argument("--open-loops")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--in", dest="page", help="the built index.html: every approved cue must be in it")
    ap.add_argument("--window", help="A:B seconds, with --in: the excerpt about to be rendered")
    ap.add_argument("--shown", help="a render: write one picture per cue beside the words said over it"); ap.add_argument("--shown-out", type=output_path)
    a = ap.parse_args()
    base = os.path.dirname(os.path.abspath(a.beats))
    out = a.out or base
    sheet = json.load(open(a.beats, encoding="utf-8"))
    rel = lambda p: p if os.path.isabs(p) else os.path.join(base, p)
    words = load_words(rel(sheet["words"]), rel(sheet["edl"]) if sheet.get("edl") else None) if sheet.get("words") else []
    grid = json.load(open(rel(sheet["grid"]), encoding="utf-8")) if sheet.get("grid") else None
    faces = json.load(open(rel(sheet["faces"]), encoding="utf-8")) if sheet.get("faces") else None
    brand = json.load(open(a.brand, encoding="utf-8")) if a.brand else {}
    min_read = sheet.get("min_read") or brand.get("motion", {}).get("min_read_hold_s", 2.0)
    dur, fps = sheet["duration"], sheet.get("fps", 60)
    errors, warnings, resolved, notes = [], [], [], []
    creator = brand.get("creator") or {}
    registry = registry_names()
    size = safe_zone.size_of(safe_zone.profiles(base).get(sheet.get("profile")) or safe_zone.DEFAULTS.get(sheet.get("profile")) or sheet)
    max_gap = sheet.get("max_gap", PORTRAIT_GAP if size[1] > size[0] else None)
    loops_path = a.open_loops
    if loops_path is None:
        candidate = os.path.join(base, "OPEN-LOOPS.json")
        loops_path = candidate if os.path.exists(candidate) else None
    loop_errors, loop_rows = check_open_loops(loops_path, dur) if loops_path else ([], [])
    errors.extend(loop_errors)
    previous = None
    for c in sheet["cues"]:
        if c.get("status") == "rejected":
            continue
        r = dict(c, content=dict(c.get("content") or {}))
        if "beat" in c:
            if not grid:
                errors.append(f"{c['id']}: beat cue but no grid"); continue
            beats = [b["t"] if isinstance(b, dict) else b for b in grid["beats"]]
            bi, frac = int(c["beat"]), c["beat"] - int(c["beat"])  # half-beats (24.5) interpolate on the grid
            if bi >= len(beats):
                errors.append(f"{c['id']}: beat {c['beat']} beyond the grid ({len(beats)} beats)"); continue
            spb = grid.get("seconds_per_beat") or (beats[1] - beats[0])
            r["start"] = beats[bi] + frac * spb + c.get("offset", 0.0)
            r["end"] = r["start"] + c.get("hold_beats", 2) * spb
        elif "anchor" in c:
            times = hits_of(words, c["anchor"])
            if len(times) > 1 and "occurrence" not in c:
                errors.append(f"{c['id']}: \"{c['anchor']}\" is said {len(times)} times ("
                              + ", ".join(f"{i} at {t:.2f}s" for i, t in enumerate(times, 1)) + "); set \"occurrence\" or use a longer phrase")
                continue
            s, e, near = find(words, c["anchor"], c.get("occurrence", 1))
            if s is None:
                errors.append(f"{c['id']}: anchor '{c['anchor']}' not found" + (f"; nearest: {near}" if near else ""))
                continue
            r["start"] = max(s + c.get("offset", 0.0), 0.0)
            if c.get("until_start"):
                us, _, near2 = find(words, c["until_start"], 1, after=s + 0.01)
                if us is None:
                    errors.append(f"{c['id']}: until_start '{c['until_start']}' not found after the anchor"); continue
                r["end"] = us + c.get("tail", -0.05)
            elif c.get("until"):
                _, ue, near2 = find(words, c["until"], 1, after=s)
                if ue is None:
                    errors.append(f"{c['id']}: until '{c['until']}' not found after the anchor"); continue
                r["end"] = ue + c.get("tail", 0.4)
            else:
                r["end"] = r["start"] + c.get("hold", min_read)
            r["anchor_time"] = round(s, 3)
            if previous and s < previous[1] - 1e-6:
                warnings.append(f"{c['id']}: anchored at {s:.2f}s, before {previous[0]} listed above it ({previous[1]:.2f}s); "
                                f"check its occurrence, or list the cues in order")
            previous = (c["id"], s)
            if "key_second" in c:
                key, lead = float(c["key_second"]), s - r["start"]
                if key < lead:
                    r["start"] = s - key
                r["content"]["media_start"] = round(max(key - lead, 0.0), 4)
        elif "gesture" in c:
            try:
                g = gesture_time(c["gesture"], base)
            except (OSError, ValueError, KeyError) as exc:
                errors.append(f"{c['id']}: gesture: {exc}"); continue
            r["start"] = max(g + c.get("offset", 0.0), 0.0); r["end"] = r["start"] + c.get("hold", min_read)
            if grid:
                beat = min((b["t"] if isinstance(b, dict) else b for b in grid["beats"]), key=lambda t: abs(t - g))
                notes.append(f"{c['id']}: the gesture is at {g:.3f}s, {(g - beat) * fps:+.0f} frames from the nearest beat ({beat:.3f}s)")
        elif "at" in c:
            r["start"] = float(c["at"]); r["end"] = r["start"] + c.get("hold", min_read)
        else:
            errors.append(f"{c['id']}: needs anchor, beat, gesture, or at"); continue
        r["end"] = max(r["end"], r["start"] + c.get("hold_min", 0.0))
        if r["content"].get("tuck_on"):
            tuck, _, near = find(words, r["content"]["tuck_on"], 1, after=r["start"])
            if tuck is None:
                errors.append(f"{c['id']}: tuck_on '{r['content']['tuck_on']}' not found after the cue starts" + (f"; nearest: {near}" if near else ""))
            else:
                r["content"]["tuck_at"] = round(tuck, 3)
        if c.get("kind") == "punch-in":
            r["scale"] = c.get("scale", 1.12)
            if not isinstance(r["scale"], (int, float)) or not 1.05 <= r["scale"] <= 2:
                errors.append(f"{c['id']}: a punch-in of {r['scale']!r} does not hide a jump; set \"scale\" between 1.05 and 2 (1.12 suits a talking head)")
        r["start"], r["end"] = round(round(r["start"] * fps) / fps, 4), round(round(r["end"] * fps) / fps, 4)
        if r["end"] > dur + 1e-6:
            errors.append(f"{c['id']}: ends at {r['end']:.2f}s, after the piece ({dur:g}s), so the render cuts it off: "
                          + end_at(c, r, dur, grid))
        held, need, texts = r["end"] - r["start"], hold_needed(r), cue_texts(r)
        flashes = c.get("flash") and word_count(texts) <= 3
        if held < need - 1e-6:
            what = "a contact card" if need == CONTACT_HOLD and is_contact_card(r) else f"{word_count(texts)} words"
            errors.append(f"{c['id']}: {what} up for {held:.2f}s; it takes {need:g}s to read: set \"hold_min\": {need:g}, or cut it to "
                          f"{max(int(held / SECONDS_PER_WORD), 1)} words")
        elif c.get("kind") in TEXT_KINDS and held < min_read - 1e-6 and not flashes:
            warnings.append(f"{c['id']}: text on screen {held:.2f}s < read time {min_read}s: set \"hold_min\": {min_read:g}")
        if c.get("kind") != "word-highlight" and texts:
            found, problems = cue_sources(r, sheet)
            errors += [f"{c['id']}: {p}" for p in problems]
            own = [creator.get("on_screen_name"), brand.get("name")]
            faults = check_facts(texts, found, registry, own)
            if faults:
                errors.append(f"{c['id']}: " + "; ".join(f"\"{what}\" is on screen and {why}" for what, why in faults) + ("" if found else
                              f"; add \"source\": {{\"says\": \"<the exact words with {faults[0][0]}>\", \"from\": \"<link or file>\"}}"))
        for name in creator.get("never_use_names") or []:
            if any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", t, re.I) for t in texts):
                errors.append(f"{c['id']}: shows \"{name}\"; on screen the creator is \"{creator.get('on_screen_name') or '(set creator.on_screen_name)'}\"")
        for claim in sheet.get("retired_claims") or []:
            if any(claim.lower() in t.lower() for t in texts):
                errors.append(f"{c['id']}: still shows the retired claim \"{claim}\"")
        label = r["content"].get("kicker") or r["content"].get("number")
        if label and r["content"].get("title"):
            warnings.append(f"{c['id']}: \"{label}\" is a label above a heading; the scaffold writes one line, so put it in the title")
        if slogan(r["content"].get("title") or ""):
            warnings.append(f"{c['id']}: \"{r['content']['title']}\" reads as a slogan; name what the viewer is looking at")
        zone = c.get("zone")
        if faces and faces.get("keep_clear") and zone and zone != "full" and not c.get("cover_face"):
            if overlap(ZONE_BOX.get(zone, [0, 0, 0, 0]), faces["keep_clear"]):
                warnings.append(f"{c['id']}: zone '{zone}' overlaps the face keep-clear box {faces['keep_clear']}; "
                                f"use a free zone or set cover_face with a reason")
        resolved.append(r)
    resolved.sort(key=lambda r: r["start"])
    for i, p in enumerate(resolved):
        for q in resolved[i + 1:]:
            if q["start"] >= p["end"]:
                break
            layered = p.get("overlay_of") == q["id"] or q.get("overlay_of") == p["id"]
            if p.get("zone") and p.get("zone") == q.get("zone") and p.get("zone") != "full" and not layered:
                warnings.append(f"{p['id']} and {q['id']} share zone '{p['zone']}' between {q['start']:.2f}s and "
                                f"{min(p['end'], q['end']):.2f}s")
    for r in resolved:
        live = [x for x in resolved if x.get("kind") in TEXT_KINDS and x["start"] <= r["start"] < x["end"]]
        if len(live) > 2:
            warnings.append(f"{r['start']:.2f}s: {len(live)} text elements on screen at once ({', '.join(x['id'] for x in live)})")
        entering = [x for x in resolved if x.get("kind") in TEXT_KINDS and r["start"] <= x["start"] < r["start"] + 1.0]
        if len(entering) > 2 and entering[0] is r:
            warnings.append(f"{r['start']:.2f}s: {len(entering)} texts enter within 1 s ({', '.join(x['id'] for x in entering)}); space them out")
    errors += check_cover(resolved) + check_source_files(sheet, resolved, base)
    clip_errors, clip_warnings = check_clips(resolved, base)
    errors += clip_errors; warnings += clip_warnings + check_returns(resolved)
    if max_gap:
        errors += check_gaps(resolved, dur, max_gap, words)
    for claim in sheet.get("retired_claims") or []:
        errors += [f"the voice still says the retired claim \"{claim}\" at {t:.2f}s; cut that line" for t in hits_of(words, claim)]
    brief = os.path.join(base, "..", "EDIT.md")
    if not brand.get("end_card"):  # a brand's card is laid on after the render and proven by end_card.py
        errors += check_closing(resolved, open(brief, encoding="utf-8").read() if os.path.isfile(brief) else "", dur, fps, grid)
    if a.page:
        errors += check_built(resolved, a.page, [float(x) for x in a.window.split(":")] if a.window else None)
    every_source = [s for c in resolved for s in cue_sources(c, sheet)[0]] + [
        s for s in (sheet.get("sources") or {}).values() if s.get("says")]
    spoken = [(w["start"], w["text"], bool(check_facts([w["text"]], every_source, []))) for w in captions.numerals(
        captions.join_split_tokens([{"text": t, "start": s, "end": e} for s, e, t in words])) if numbers(w["text"])]
    os.makedirs(out, exist_ok=True)
    json.dump({**{k: v for k, v in sheet.items() if k != "cues"}, "cues": resolved}, open(os.path.join(out, "beats.resolved.json"), "w", encoding="utf-8"), indent=1)
    name = os.path.splitext(os.path.basename(sheet.get("composition", "index.html")))[0]
    motion = {"duration": dur, "assertions": []}
    visual = [r for r in resolved if r.get("kind") not in UNDRAWN_KINDS]
    for r in visual:
        sel = r.get("selector", f"#{r['id']}")
        motion["assertions"].append({"kind": "appearsBy", "selector": sel, "bySec": round(r["start"] + 0.5, 3)})
        if r.get("zone") != "full":
            motion["assertions"].append({"kind": "staysInFrame", "selector": sel})
    for p, q in zip(visual, visual[1:]):
        if q["start"] - p["start"] >= 0.3:
            motion["assertions"].append({"kind": "before", "a": p.get("selector", f"#{p['id']}"), "b": q.get("selector", f"#{q['id']}")})
    json.dump(motion, open(os.path.join(out, f"{name}.motion.json"), "w", encoding="utf-8"), indent=1)
    mm = lambda t: f"{int(t // 60)}:{t % 60:05.2f}"
    lines = [f"# Beat sheet ({sheet.get('timeline', '?')} timeline, {dur}s @ {fps} fps)", "",
             "| id | in | out | anchor / beat | kind | zone | content | source | status | why |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in resolved:
        what = r.get("anchor") or (f"beat {r['beat']}" if "beat" in r else "gesture" if "gesture" in r else f"at {r.get('at')}")
        origin = "; ".join(s["from"] for s in cue_sources(r, sheet)[0])
        content = "; ".join(f"{k}: {v}" for k, v in (r.get("content") or {}).items())
        lines.append(f"| {r['id']} | {mm(r['start'])} | {mm(r['end'])} | {what} | {r.get('kind', '')} | {r.get('zone', '')} | "
                     f"{content} | {origin} | {r.get('status', '')} | {r.get('why', '')} |")
    lines += ["", "## Zones over time (each char = 0.5 s)", "", "```"]
    zones = sorted({r.get("zone") for r in resolved if r.get("zone")})
    n = int(dur / 0.5) + 1
    for z in zones:
        row = ["."] * n
        for r in resolved:
            if r.get("zone") == z:
                for k in range(int(r["start"] / 0.5), min(int(r["end"] / 0.5) + 1, n)):
                    row[k] = r["id"][-1]
        lines.append(f"{z:>8} |" + "".join(row))
    lines += ["```", ""]
    if loops_path:
        lines += ["## Open loops", "", "| id | question | setup | payoff |", "|---|---|---:|---:|"]
        lines += [f"| {label} | {question.replace('|', '/')} | {setup:g}s | {payoff:g}s |"
                  for label, question, setup, payoff in loop_rows]
        lines += [f"\nSource: `{os.path.basename(loops_path)}`; payoff must be more than 2 seconds after setup.", ""]
    if spoken:
        lines += ["## Numbers said aloud", "", "Check each against a primary source; a wrong one is cut or corrected on screen.", "",
                  "| time | number | source |", "|---|---|---|"]
        lines += [f"| {mm(t)} | {text} | {'to find' if missing else 'in sources'} |" for t, text, missing in spoken] + [""]
    if errors or warnings:
        lines += ["## Findings", ""] + [f"- ERROR {e}" for e in errors] + [f"- warn {w}" for w in warnings]
    open(os.path.join(out, "BEATS.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    if a.shown:
        print("wrote", shown_sheet(a.shown, resolved, words, a.shown_out or os.path.join(out, "shown.jpg")))
    for e in errors:
        print("ERROR", e)
    for w in warnings:
        print("warn ", w)
    for n in notes:
        print("note ", n)
    unsourced = [f"{t:.2f}s {text}" for t, text, missing in spoken if missing]
    if unsourced:
        print(f"check {len(unsourced)} spoken numbers against a source (listed in BEATS.md): " + ", ".join(unsourced[:6]))
    wanted = [c for c in sheet["cues"] if c.get("status") != "rejected"]
    print(f"{len(resolved)}/{len(wanted)} cues resolved; {len(errors)} errors, {len(warnings)} warnings; "
          f"wrote beats.resolved.json, BEATS.md, {name}.motion.json in {out}")
    sys.exit(1 if errors or (a.strict and warnings) else 0)


if __name__ == "__main__":
    main()
