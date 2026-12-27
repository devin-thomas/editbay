#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = ["uppercut-screen-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-screen-text%401.0.1/uppercut_screen_text-1.0.1-py3-none-any.whl", "uppercut-contact-sheet>=1.0.0"]
# ///
"""Will the text in this screen footage read on a phone? Cap height as the viewer gets it, per shot.

Usage:
  uv run mobile_check.py VIDEO_OR_STILL [--shots A:B,C:D=term|term] [--about TERM]... [--card-width 1024]
                         [--crop X,Y,W,H] [--min-cap 28] [--safe 120,288,888,1248] [--sheet OUT.jpg] [--json OUT]

  A finished 1080x1920 render is measured as it is. A screen source that will sit in a card takes --card-width, the
  card's width on the 1080 px frame (a Short's screen card is 1024); --crop measures a punch-in of that source.
  --about     the words the narration points at (repeatable). Without it, the body text is measured: the cap height
              that half of the characters on screen are under. A shot can name its own words: 12:18=install|pricing.
  --shots     the screen stretches of the cut list, seconds. Each is read at its middle, and once a second when it
              is longer than 5 s. Without --shots the whole file is read once a second.
  --sheet     writes every sampled frame at phone size (390 px across the 1080 px frame) on contact sheets
              OUT_01.jpg, ..., to look at.

A shot fails as small-text (cap height under --min-cap on the 1080x1920 frame), unread (the narrated words cannot be
read at all) or safe-zone (narrated words outside the area a phone's interface leaves clear, in a portrait render).
Each small-text shot prints the punch-in that reaches the floor and the command that re-checks it; when a punch-in
would enlarge the source more than 1.5 times or cut the words, it says to record the screen again, larger.
Exit 0: every shot reads. Exit 1: at least one fails. Exit 2: bad input.

Measured 2026-12-26 (synthetic frames, Arial): 60 px type measures within 15 percent of its 43 px cap height;
28 px interface text on a 3840 px desktop grab, in a 1024 px card, measures under 8 px and fails. The 28 px floor is
about 10 pt on a phone. Reading and measuring are the uppercut-screen-text package.
"""
import argparse
import json
import sys
from pathlib import Path

from PIL import Image
from uppercut_contact_sheet import Tile, save_paged
from uppercut_screen_text import Reader, cap_height, grab, probe, punch_in

from ffpin import FFMPEG, FFPROBE
from output_path import output_path

PHONE_WIDTH, FRAME_WIDTH = 390, 1080


def die(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def squash(text):
    return "".join(text.split()).casefold()


def parse_shots(text, about, duration):
    if not text:
        return [(0.0, duration, about, True)]
    out = []
    for part in filter(None, (p.strip() for p in text.split(","))):
        times, _, words = part.partition("=")
        try:
            a, b = (float(v) for v in times.split(":"))
        except ValueError:
            die(f"--shots takes A:B or A:B=word|word, not {part!r}")
        out.append((a, b, [w for w in words.split("|") if w] or about, False))
    return out


def sample_times(a, b, whole):
    if not whole and b - a <= 5:
        return [(a + b) / 2]
    n = max(1, round(b - a))
    return [a + (i + 0.5) * (b - a) / n for i in range(n)]


def read_shot(reader, video, info, window, crop, whole, sheet):
    """[(cap in source px, characters, box, text, seconds)] over the shot's sampled frames."""
    cx, cy, cw, ch = crop
    lines = []
    for t in sample_times(*window, whole):
        try:
            frame = grab(video, t, info.width, info.height, FFMPEG)[cy:cy + ch, cx:cx + cw]
        except ValueError as e:
            die(str(e))
        if sheet is not None:
            sheet.append((frame, f"{t:.2f} s"))
        for text, box, score in reader(frame):
            cap = cap_height(frame, box)
            if score >= 0.6 and len(squash(text)) >= 3 and cap:
                lines.append((cap, len(squash(text)), box, text, t))
    return lines


def judge(lines, words, scale, safe, portrait_render):
    """(the line that was measured or None, faults for unread words and words outside the safe zone)."""
    faults, picked = [], None
    if words:
        for word in words:
            hits = [ln for ln in lines if squash(word) in squash(ln[3])]
            if not hits:
                faults.append({"reason": "unread", "detail": f"{word!r} cannot be read in this shot"})
                continue
            best = max(hits)
            picked = min(picked, best) if picked else best
            out = [v * scale for v in best[2]]
            right = safe[2] if out[3] <= 840 else min(safe[2], 800)  # the like and comment buttons
            if portrait_render and (out[0] < safe[0] or out[1] < safe[1] or out[2] > right or out[3] > safe[3]):
                faults.append({"reason": "safe-zone", "detail": f"{word!r} sits at x {out[0]:.0f}-{out[2]:.0f} "
                               f"y {out[1]:.0f}-{out[3]:.0f}; keep x {safe[0]}-{right}, y {safe[1]}-{safe[3]}"})
    elif lines:
        seen, total = 0, sum(ln[1] for ln in lines)
        for ln in sorted(lines):
            seen += ln[1]
            if seen * 2 >= total:
                picked = ln
                break
    return picked, faults


def write_sheet(path, frames, target):
    width = round(PHONE_WIDTH * target / FRAME_WIDTH)
    tiles = [Tile(Image.fromarray(frame), label) for frame, label in frames]
    height = round(width * frames[0][0].shape[0] / frames[0][0].shape[1])
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    return save_paged(tiles, str(out.with_suffix("")), 12, ext=out.suffix.lstrip(".") or "jpg", cell=(width, height),
                      cols=3)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--shots")
    ap.add_argument("--about", action="append", default=[])
    ap.add_argument("--card-width", type=int)
    ap.add_argument("--crop", help="X,Y,W,H of the source")
    ap.add_argument("--min-cap", type=float, default=28)
    ap.add_argument("--safe", default="120,288,888,1248")
    ap.add_argument("--sheet", type=output_path)
    ap.add_argument("--json", type=output_path)
    a = ap.parse_args()
    if not Path(a.video).is_file():
        die(f"no such file: {a.video}")
    try:
        info = probe(a.video, FFPROBE)
        safe = [int(v) for v in a.safe.split(",")]
        crop = tuple(int(v) for v in a.crop.split(",")) if a.crop else (0, 0, info.width, info.height)
        cx, cy, cw, ch = crop
    except ValueError as e:
        die(str(e))
    if cx < 0 or cy < 0 or cw < 2 or ch < 2 or cx + cw > info.width or cy + ch > info.height:
        die(f"--crop {a.crop} is not inside the {info.width}x{info.height} frame")
    target = a.card_width or FRAME_WIDTH
    scale = target / cw
    portrait_render = not a.card_width and not a.crop and info.height > info.width
    shots, reader, sheet = [], Reader(), [] if a.sheet else None
    for n, (start, end, words, whole) in enumerate(parse_shots(a.shots, a.about, info.duration), 1):
        lines = read_shot(reader, a.video, info, (start, end), crop, whole, sheet)
        picked, faults = judge(lines, words, scale, safe, portrait_render)
        shot = {"shot": n, "start": round(start, 3), "end": round(end, 3), "lines": len(lines),
                "cap_px": round(picked[0] * scale, 1) if picked else None, "text": picked[3] if picked else None,
                "punch_in": None, "faults": faults}
        if picked and picked[0] * scale < a.min_cap:
            shot["punch_in"] = punch_in(picked[2], picked[0], a.min_cap, target, (info.width, info.height), crop)
            faults.append({"reason": "small-text", "detail": f"{picked[3]!r} has a {picked[0] * scale:.1f} px cap "
                           f"height at {picked[4]:.2f} s; the floor is {a.min_cap:g} px"})
        shots.append(shot)
    if sheet:
        print("phone-size sheets:", ", ".join(str(p) for p in write_sheet(a.sheet, sheet, target)))
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({"video": str(a.video), "scale": round(scale, 4), "min_cap": a.min_cap,
                                            "shots": shots}, indent=1), encoding="utf-8")
    for shot in shots:
        where = f"shot {shot['shot']} {shot['start']:.2f}-{shot['end']:.2f} s"
        if not shot["faults"]:
            print(f"ok   {where}: " + (f"{shot['cap_px']} px" if shot["cap_px"] else "no text"))
            continue
        for fault in shot["faults"]:
            print(f"FAIL {where}: {fault['reason']}: {fault['detail']}")
        if shot["punch_in"]:
            x, y, w, h = shot["punch_in"]
            card = f" --card-width {a.card_width}" if a.card_width else ""
            print(f"     punch in: crop={w}:{h}:{x}:{y} (re-check: uv run {Path(__file__).resolve()} {a.video}"
                  f"{card} --crop {x},{y},{w},{h})")
        elif any(f["reason"] == "small-text" for f in shot["faults"]):
            print("     record this screen again, larger: a website in the phone simulator (app-capture web mode), "
                  "an app at a larger zoom; or set the words as a card in the composition")
    sys.exit(1 if any(s["faults"] for s in shots) else 0)


if __name__ == "__main__":
    main()
