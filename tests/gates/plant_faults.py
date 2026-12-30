#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-video-checks>=1.1.2"]
# ///
"""Plant faults in the moving shots of a real video and see which ones the picture checks find.

  uv run tests/gates/plant_faults.py VIDEO [--shots 6] [--seed 1] [--jobs 3] [--json out.json]

The synthetic clips of the other gate tests prove that a check can fail and pass. This proves it on footage: it picks shots at
random among the half that move most, cuts each out with half a second on both sides, and encodes that excerpt eight times:
untouched, and with one fault each at a random frame of the shot. A fault that nobody could see is not planted: a disc goes
where it stands out, a blank on a frame that is not dark there, a repeat between frames that move (beside a hold it only makes the hold longer).
No frame beside a cut is used: what the spike check leaves out there is written in its docstring.

  white     the frame is white
  disc      a bright disc on one frame, a sixteenth of the picture wide, at a random place where it can be seen
  blank     the middle of the picture (two thirds of it each way) is black on one frame
  stranger  the frame is one from elsewhere in the video
  repeat    the frame shows the one before it again
  shake-1   every second frame of the shot is 1 px to the right
  shake-05  every second frame of the shot is half a pixel to the right

frame_metrics.py and jitter.py then run on each file the way verify_report.py runs them. A planted fault is caught when its
gate names its frame (or its shot). What the untouched excerpt reports is listed for a person to look at; any other fault more than
three frames from the planted one is a false alarm. Exit 1 when something was missed or reported. Every excerpt is made at the video's full size, so the run time follows the size: a minute or three."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
import uppercut_video_checks as vc  # noqa: E402

from ffpin import FFMPEG, FFPROBE  # noqa: E402

KINDS = {"untouched": None, "white": "spike", "disc": "spike", "blank": "spike", "stranger": "spike", "repeat": "stutter",
         "shake-1": "jitter", "shake-05": "jitter"}
MARGIN = 0.5    # seconds of the shots on both sides
SEEN = 0.25     # a disc has to stand out from what it covers by this much of full scale
DARK = 0.15     # the middle of a frame under this luma is too dark for a blank to show


def frames(video, info, first, count):
    """Planar 4:2:0 frames, as one (height * 3 / 2, width) array each."""
    seek = ["-ss", f"{(first - 0.5) / info.fps:.4f}"] if first else []
    return vc.raw_frames([*seek, "-i", str(video), "-an", "-frames:v", str(count), "-pix_fmt", "yuv420p"],
                         (info.height * 3 // 2, info.width), ffmpeg=FFMPEG)


def moved(plane, pixels):
    """A plane moved right by a whole or a fractional number of pixels."""
    whole, part = int(pixels), pixels - int(pixels)
    out = np.roll(plane, whole, axis=1)
    return out if not part else np.round(out * (1.0 - part) + np.roll(out, 1, axis=1) * part).astype(np.uint8)


def shaken(frame, info, pixels):
    h, w = info.height, info.width
    chroma = frame[h:].reshape(2, h // 2, w // 2)
    return np.concatenate([moved(frame[:h], pixels), np.stack([moved(c, pixels / 2) for c in chroma]).reshape(h // 2, w)])


def paint(frame, info, mask, luma):
    """A copy with one grey level where the mask is set."""
    h, w = info.height, info.width
    out = frame.copy()
    out[:h][mask] = luma
    out[h:].reshape(2, h // 2, w // 2)[:, mask[::2, ::2]] = 128
    return out


def disc(frame, info, rng):
    """Where a bright disc can be seen: its mask, and its place as shares of the picture."""
    h, w = info.height, info.width
    rows, columns = np.ogrid[:h, :w]
    for _ in range(200):
        x, y = rng.uniform(0.08, 0.92) * w, rng.uniform(0.12, 0.88) * h
        mask = (columns - x) ** 2 + (rows - y) ** 2 <= (w / 32) ** 2
        if (235 - frame[:h][mask].mean()) / 219 >= SEEN:
            return mask, (round(x / w, 2), round(y / h, 2))
    raise SystemExit("this shot is too bright for a bright disc to be seen")


def excerpt(video, info, shot, kind, at, stranger, seed, out):
    """Encode shot with its margins and one fault. Returns where a disc went."""
    first, count, start, end = shot
    rng, place, last, h, w = np.random.default_rng(seed), None, None, info.height, info.width
    encode = subprocess.Popen([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}",
                               "-r", f"{info.fps:g}", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", str(out)],
                              stdin=subprocess.PIPE)
    for k, frame in enumerate(frames(video, info, first, count)):
        n = first + k
        made = frame
        if kind.startswith("shake") and start <= n < end and (n - start) % 2:
            made = shaken(frame, info, {"shake-1": 1.0, "shake-05": 0.5}[kind])
        elif n == at:
            if kind == "white":
                made = paint(frame, info, np.ones((h, w), bool), 235)
            elif kind == "blank":
                mask = np.zeros((h, w), bool)
                mask[h // 6:h - h // 6, w // 6:w - w // 6] = True
                made = paint(frame, info, mask, 16)
            elif kind == "disc":
                mask, place = disc(frame, info, rng)
                made = paint(frame, info, mask, 235)
            elif kind == "stranger":
                made = next(frames(video, info, stranger, 1))
            elif kind == "repeat":
                made = last
        last = frame
        encode.stdin.write(made.tobytes())
    encode.stdin.close()
    if encode.wait():
        raise SystemExit(f"ffmpeg could not write {out}")
    return place


def moments(s, start, end):
    """The frames of a shot on which each kind of fault can be seen."""
    inside = [n for n in range(start + 5, end - 5) if s.scene[n - 1:n + 3].min() > 0.4]
    light = [n for n in inside if s.colour[n][0][1:5, 1:5].mean() > DARK]
    moving = [n for n in inside if s.difference[n - 3:n + 4].min() >= max(0.005, 0.5 * np.median(s.difference[n - 4:n + 5]))]
    return {"blank": light, "repeat": moving}, inside


def measure(path):
    """[(gate, seconds, text)] from the two tools."""
    run = lambda name, *args: subprocess.run([sys.executable, str(TOOLS / name), str(path), *map(str, args)],
                                             capture_output=True, text=True, encoding="utf-8", errors="replace")
    of_frames, of_jitter = path.with_suffix(".frames.json"), path.with_suffix(".jitter.json")
    for done, made in ((run("frame_metrics.py", "--gate", "cut-frame,spike,stutter", "--json", of_frames), of_frames),
                       (run("jitter.py", "--cuts", of_frames, "--json", of_jitter), of_jitter)):
        if done.returncode not in (0, 1) or not made.exists():
            raise SystemExit(f"{made.name} was not made: {done.stderr[-600:]}")
    found = [(gate, f["t"], f["text"]) for gate, faults in json.loads(of_frames.read_text(encoding="utf-8"))["faults"].items() for f in faults]
    return found + [("jitter", r["t"], f"{r['px']} px over {r['share'] * 100:.0f}% of the picture")
                    for r in json.loads(of_jitter.read_text(encoding="utf-8")) if not r["ok"]]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("--shots", type=int, default=6); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=3); ap.add_argument("--json")
    a = ap.parse_args()
    info = vc.probe(a.video, ffprobe=FFPROBE)
    s = vc.FrameSeries.read(a.video, ffmpeg=FFMPEG, ffprobe=FFPROBE)
    edges, rng = [0, *s.cuts(), s.count], np.random.default_rng(a.seed)
    long = [(b, c, float(s.difference[b + 1:c].mean())) for b, c in zip(edges, edges[1:]) if 1.2 <= (c - b) / s.fps <= 12]
    lively = [shot for shot in long if shot[2] >= np.median([m for *_, m in long])]
    margin, jobs = round(MARGIN * s.fps), []
    for number in sorted(rng.choice(len(lively), min(a.shots, len(lively)), replace=False)):
        start, end, _ = lively[number]
        first, last = max(0, start - margin), min(s.count, end + margin)
        special, inside = moments(s, start, end)
        for kind in KINDS:
            choice = special.get(kind, inside)
            if not choice:
                continue
            at = int(rng.choice(choice))
            far = [n for n in rng.integers(0, s.count, 50) if abs(n - at) > 5 * s.fps and np.abs(s.colour[n] - s.colour[at]).mean() > 0.05]
            jobs.append(((first, last - first, start, end), kind, at, int(far[0]) if far else (at + s.count // 2) % s.count, int(rng.integers(1 << 30))))
    rows = []
    with tempfile.TemporaryDirectory(prefix="editbay-plant-") as folder, ThreadPoolExecutor(a.jobs) as pool:
        def one(job):
            shot, kind, at, stranger, seed = job
            path = Path(folder) / f"{shot[2]}-{kind}.mp4"
            place = excerpt(a.video, info, shot, kind, at, stranger, seed, path)
            found = measure(path)
            path.unlink()
            first, _, start, end = shot
            due = (lambda t: (start - first - 1) / s.fps <= t <= (end - first) / s.fps) if kind.startswith("shake") else \
                (lambda t: abs(t - (at - first) / s.fps) < 1.6 / s.fps)
            mine = [f for f in found if f[0] == KINDS[kind] and due(f[1])]
            return {"shot": [round(start / s.fps, 2), round(end / s.fps, 2)], "kind": kind, "at": round(at / s.fps, 3), "place": place,
                    "caught": bool(mine) if KINDS[kind] else None, "other": [f for f in found if f not in mine and abs(f[1] - (at - first) / s.fps) > 3.5 / s.fps]}
        own = {}   # what the video itself shows in each excerpt, from the untouched copy, which comes first
        for row in pool.map(one, jobs):
            rows.append(row)
            if row["kind"] == "untouched":
                own[tuple(row["shot"])] = {f[:2] for f in row["other"]}
            else:
                row["other"] = [f for f in row["other"] if f[:2] not in own.get(tuple(row["shot"]), ())]
            if row["caught"] is False or row["other"]:
                print(f"{'MISSED' if row['caught'] is False else 'THERE' if row['kind'] == 'untouched' else 'FALSE':6} {row['kind']:9} shot {row['shot'][0]}-{row['shot'][1]}s, planted at "
                      f"{row['at']}s{' ' + str(row['place']) if row['place'] else ''} {[' '.join(map(str, f)) for f in row['other']] or ''}", flush=True)
    for kind, gate in KINDS.items():
        of = [r for r in rows if r["kind"] == kind]
        caught = f"{sum(r['caught'] for r in of)} of {len(of)} caught by {gate}" if gate else f"{len(of)} excerpts"
        print(f"{kind:10} {caught}, {sum(len(r['other']) for r in of)} {'false alarms' if gate else 'faults in the video itself'}")
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    sys.exit(any(r["caught"] is False or r["other"] for r in rows))


if __name__ == "__main__":
    main()
