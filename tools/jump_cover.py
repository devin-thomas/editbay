#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-caption-groups>=1.1.0"]
# ///
"""The joins of a cut where the picture jumps, against the beat sheet and the render: is each one hidden?

Usage:
  jump_cover.py cut/ --beats beats/beats.resolved.json                       the plan, before anything renders
  jump_cover.py cut/ --beats beats/beats.resolved.json --render renders/review.mp4 [--offset S] [--json out.json]
  jump_cover.py cut/ --beats beats/beats.json --fix beats/beats.json         writes the cues that are missing into the sheet
Reads cut/JUMPS.json and cut/cut.render.json, as cut_render.py writes them. A jump is hidden by
  a punch-in ({"kind": "punch-in", "at": S, "hold": S, "scale": 1.12}) that starts or ends on it: the size of the footage
  changes there, so the jump reads as a cut. One that runs over the join shows the jump, larger.
  a full-frame picture over it: a cover, a takeover, or footage in zone "full".
With --render the file has the last word. A join where the picture does not jump is hidden, whatever drew over it, and so is one
where the build draws something else on one side. A join whose frames on both sides are the bare cut's own is not, whatever the
sheet says: the build is older than the sheet. --offset is where the cut starts in the render.
Exit 1 names each open join, its time and the cue to add. One punch-in covers two jumps, one at each end.
"""
import argparse
import json
import os
import subprocess
import sys

import numpy as np

from beats_check import is_opaque_full
from edl import tool_command
from ffpin import FFMPEG, FFPROBE
from output_path import output_path

SCALE = 1.12
SMALL = (192, 108)


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def punch_ins(cues):
    return [c for c in cues if c.get("kind") == "punch-in"]


def scale_at(cues, t):
    return next((float(c.get("scale", SCALE)) for c in reversed(punch_ins(cues)) if c["start"] <= t < c["end"]), 1.0)


def hiding(cues, t, frame):
    """The cue that hides a jump at t, or None. `frame` is the length of one."""
    over = next((c for c in cues if is_opaque_full(c) and c["start"] <= t + frame / 2 and c["end"] >= t + frame / 2), None)
    if over or abs(scale_at(cues, t + frame) - scale_at(cues, t - frame)) < 0.05:
        return over
    return next(c for c in punch_ins(cues) if min(abs(c["start"] - t), abs(c["end"] - t)) <= frame + 1e-6)


def timed(cues, frame):
    """Cues of a sheet with start and end; one placed with "at" needs no words to resolve."""
    out = []
    for c in cues:
        if "start" not in c and "at" in c:
            c = {**c, "start": float(c["at"]), "end": float(c["at"]) + c.get("hold", 2.0)}
        if "start" in c and "end" in c and c.get("status") != "rejected":
            out.append({**c, "start": round(c["start"] / frame) * frame, "end": round(c["end"] / frame) * frame})
    return out


def missing_cues(open_joins, joins, cues, seconds, frame):
    """The punch-ins that hide the open joins: each held to the next join, whose own jump its end hides."""
    new, taken = [], {c.get("id") for c in cues}
    for t in open_joins:
        now = cues + timed(new, frame)
        if hiding(now, t, frame):
            continue
        end = min([j for j in joins if j > t + frame] + [c["start"] for c in punch_ins(now) if c["start"] > t + frame] + [seconds])
        beside = {scale_at(now, t - frame), scale_at(now, end + frame) if end < seconds else 1.0}
        n = next(n for n in range(1, 999) if f"J{n}" not in taken)
        taken.add(f"J{n}")
        new.append({"id": f"J{n}", "kind": "punch-in", "at": round(t, 3), "hold": round(end - t, 3),
                    "scale": next(s for s in (SCALE, 1.24, 1.36) if all(abs(s - b) >= 0.05 for b in beside)),
                    "why": "hides the jump where the cut joins two takes"})
    return new


def rate(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate", "-of", "json", path],
                         capture_output=True, text=True, encoding="utf-8").stdout
    v = json.loads(out)["streams"][0]
    num, den = v["r_frame_rate"].split("/")
    return float(num) / float(den), v["width"], v["height"]


def frames(path, first, count, fps, shape=None):
    """`count` small gray frames from frame `first`; `shape` crops the picture to fill a frame of that shape, as the scaffold does."""
    fill = f"scale={shape[0]}:{shape[1]}:force_original_aspect_ratio=increase,crop={shape[0]}:{shape[1]}," if shape else ""
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-ss", f"{max((first - 0.1) / fps, 0):.6f}", "-i", path, "-an", "-vf",
                          f"{fill}scale={SMALL[0]}:{SMALL[1]}:flags=area,format=gray", "-frames:v", str(count), "-f", "rawvideo", "-"], capture_output=True).stdout
    size = SMALL[0] * SMALL[1]
    return np.frombuffer(raw[:len(raw) // size * size], np.uint8).reshape(-1, SMALL[1], SMALL[0]).astype(np.int16)


def scaled(frame, scale):
    """The frame as a punch-in draws it: larger about its middle."""
    h, w = frame.shape
    pick = lambda n: np.clip(((np.arange(n) + 0.5 - n / 2) / scale + n / 2).astype(int), 0, n - 1)
    return frame[pick(h)][:, pick(w)]


def is_bare(shown, cut, scale):
    """The render shows the cut's own frame at its own size. Captions and cards cover parts of it: the middle value ignores them."""
    off = lambda f: float(np.median(np.abs(shown - f)))
    plain = off(cut)
    return plain <= 4 and plain < off(scaled(cut, scale)) * 0.6


def in_render(render, cut, t, offset, scale):
    """(the picture jumps there, how many of its two sides are the bare cut) at a join, from the pixels."""
    fps, w, h = rate(render)
    cut_fps = rate(cut)[0]
    at = round((t + offset) * fps)
    first = max(at - 3, 0)
    f = frames(render, first, 6, fps)
    if len(f) < at - first + 1:
        return False, 0
    share = lambda a, b: float((np.abs(a - b) > 12).mean())
    step = [share(a, b) for a, b in zip(f, f[1:])]
    k = max(range(len(step)), key=lambda i: step[i])
    jumps = step[k] > 0.01 and step[k] > 3 * max([s for i, s in enumerate(step) if abs(i - k) == 1], default=0)
    own = round(t * cut_fps)
    c = frames(cut, max(own - 1, 0), 2, cut_fps, (w // 2 * 2, h // 2 * 2))
    i = at - first
    if len(c) < 2 or i < 1:
        return jumps, 0
    return jumps, is_bare(f[i - 1], c[0], scale) + is_bare(f[i], c[1], scale)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cut", help="the cut's folder"); ap.add_argument("--beats", required=True); ap.add_argument("--render")
    ap.add_argument("--offset", type=float, default=0.0); ap.add_argument("--json", type=output_path); ap.add_argument("--fix", metavar="BEATS.json")
    a = ap.parse_args()
    listing = os.path.join(a.cut, "JUMPS.json")
    jumps = [j["t"] for j in read_json(listing)["jumps"]] if os.path.isfile(listing) else []
    report = next((read_json(p) for p in (os.path.join(a.cut, "cut.render.json"),) if os.path.isfile(p)), {})
    sheet = read_json(a.beats)
    frame = 1 / sheet.get("fps", 60)
    seconds = report.get("seconds") or sheet.get("duration") or max(jumps, default=0) + 2
    joins = sorted({j["t"] for j in report.get("joins", [])} | set(jumps))
    cues = timed(sheet.get("cues") or [], frame)
    cut = os.path.join(a.cut, report.get("out", "cut.mp4"))
    if a.render and not os.path.isfile(a.render):
        raise SystemExit(f"jump_cover: no such render: {a.render}")
    if a.render and jumps and not os.path.isfile(cut):
        raise SystemExit(f"jump_cover: {cut} is not there to compare the render with. Render the cut: "
                         + tool_command("cut_render.py", os.path.join(a.cut, "edl.json")))
    open_joins, faults, stale = [], [], False
    for t in jumps:
        cue = hiding(cues, t, frame)
        seen, bare = in_render(a.render, cut, t, a.offset, float((cue or {}).get("scale", SCALE))) if a.render else (True, 0)
        if bare == 1 or cue and not (seen and bare) or not seen and not bare:
            continue
        where = f"{t + a.offset:.3f}s join {joins.index(t) + 1} of {len(joins)}"
        if cue:
            stale = True
            faults.append({"t": t, "text": f"{where}: the picture jumps; {cue.get('id')} is in the beat sheet and not in the render, so build and render again"})
        else:
            open_joins.append(t)
            faults.append({"t": t, "text": f"{where}: the picture jumps and nothing hides it"})
    new = missing_cues(open_joins, joins, cues, seconds, frame)
    if a.fix and new:
        target = read_json(a.fix)
        taken = {c.get("id") for c in target["cues"]}
        for c in new:
            n = next(n for n in range(1, 999) if f"J{n}" not in taken)
            c["id"] = f"J{n}"
            taken.add(c["id"])
        target["cues"] += new
        with open(a.fix, "w", encoding="utf-8", newline="\n") as f:
            json.dump(target, f, ensure_ascii=False, indent=1)
        print(f"added {', '.join(c['id'] for c in new)} to {a.fix}")
        faults = [f for f in faults if f["t"] not in open_joins]
    for f in faults:
        print(f"FAULT jump-joins  {f['text']}")
    if faults and new:
        for c in new:
            print(f"add {json.dumps(c)}")
        sheet_path = os.path.join(os.path.dirname(a.beats), "beats.json")
        print("fix: " + tool_command("jump_cover.py", a.cut, "--beats", a.beats, "--fix", sheet_path if os.path.isfile(sheet_path) else a.beats))
    elif stale:
        print("fix: build the composition from the resolved sheet and render it (motion-build), then run this again")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"jumps": jumps, "faults": faults, "add": new}, f, indent=1)
    print(f"{len(jumps) - len(faults)} of {len(jumps)} jumps hidden")
    return 1 if faults else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
