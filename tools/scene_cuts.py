#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Detect cuts and dissolves and measure cut rhythm (the numbers behind "pacing").

Usage:
  scene_cuts.py VIDEO [--threshold 0.3] [--start S --end E] [--game-footage] [--json cuts.json]
Output JSON: {"video", "fps", "cuts": [{"t", "score", "kind": cut|flash, "frames"}], "dissolves": [{"t", "seconds", "kind":
              dissolve|fade}], "effects": [t], "shots": [...], "stats", "density"}
- cuts: the picture changes between two frames. dissolves: the frame halfway through a change is the average of the frames
  on either side of it, which is what a blend is and what a camera move is not; a blend with black or white is a fade.
  Both end a shot.
- --game-footage: a hit flash or a screen shake changes every pixel and then the same picture comes back. Those go
  to "effects" and stay inside their shot. Leave it off for an edit whose inserts of a few frames return to the same shot.
- stats: shot count, mean/median/min/max shot length, cuts per minute.
- density: cuts per 2 s window, to see acceleration (a flurry reads as a spike).
Measured on synthetic clips: blends of 6, 12, 15, 24 and 36 frames were each found once, centred within 0.1 s; 180 s of
pans, zooms and moving patterns in one take gave none.
Threshold: 0.25-0.35 for edited video; lower (0.15) catches soft cuts but also fast motion. Look at the result with
contact_sheet.py --cuts before relying on it.
"""
import argparse, json, re, statistics, subprocess

from ffpin import FFMPEG, FFPROBE
from output_path import output_path


def fps_of(video):
    r = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                        "-of", "csv=p=0", video], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    n, d = r.split("/"); return float(n) / float(d)


def detect(video, threshold, start=None, end=None):
    cmd = [FFMPEG, "-nostdin", "-hide_banner"]
    if start:
        cmd += ["-ss", str(start)]
    if end:
        cmd += ["-to", str(end)]
    cmd += ["-i", video, "-an", "-vf", f"select='gt(scene,{threshold})',metadata=print", "-f", "null", "-"]
    err = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    cuts, t = [], None
    for line in err.splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1)) + (start or 0)
        m = re.search(r"lavfi\.scene_score=([\d.]+)", line)
        if m and t is not None:
            cuts.append({"t": round(t, 3), "score": round(float(m.group(1)), 3)}); t = None
    return cuts


W, H, RATE = 24, 14, 15  # small colour frames, 15 a second, are enough to see a blend and keep this in plain Python


def small_frames(video, start, end, rate, w=W, h=H, pixels="rgb24"):
    span = (["-ss", str(start)] if start else []) + (["-to", str(end)] if end else [])
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", *span, "-i", video, "-an", "-vf", f"fps={rate},scale={w}:{h}:flags=area",
                          "-f", "rawvideo", "-pix_fmt", pixels, "-"], capture_output=True).stdout
    n = w * h * (3 if pixels == "rgb24" else 1)
    return [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]


def gap(a, b):
    """Mean difference per channel, 0-255."""
    return sum(map(abs, map(int.__sub__, a, b))) / len(a)


def dissolves(frames, detail, rate, hard, lo, min_change=12):
    """Centres where the middle frame is the average of the frames half a window either side. A slow pan or zoom passes that
    test on small frames, so it is asked again of `detail` (160x90 gray), where edges that move no longer average."""
    def blend_miss(x, y, z):
        return gap(bytes((p + q) // 2 for p, q in zip(x, z)), y) / max(gap(x, z), 1)

    found = []
    for half in (max(1, round(rate * s / 2)) for s in (0.25, 0.5, 1.0)):
        for c in range(half, len(frames) - half):
            a, b = frames[c - half], frames[c + half]
            change = gap(a, b)
            if change < min_change or any(c - half - 1 <= h <= c + half + 1 for h in hard):
                continue
            miss = blend_miss(a, frames[c], b)  # 0 for a blend, 0.5 for a cut
            # the scenes either side move less than the change between them
            around = max(gap(frames[max(0, c - 2 * half)], a), gap(b, frames[min(len(frames) - 1, c + 2 * half)]))
            if miss < 0.2 and around < 0.4 * change and blend_miss(*(detail[min(k, len(detail) - 1)] for k in (c - half, c, c + half))) < 0.25:
                near = frames[max(0, c - 2 * half):c + 2 * half + 1]
                fade = any(max(f) - min(f) < 24 and not 24 <= sum(f) / len(f) <= 231 for f in near)  # it reaches black or white
                found.append({"c": c, "half": half, "miss": miss, "change": change, "kind": "fade" if fade else "dissolve"})
    keep = []
    for f in sorted(found, key=lambda f: f["miss"] - f["change"] / 255):
        if all(abs(f["c"] - k["c"]) > f["half"] + k["half"] for k in keep):
            keep.append(f)
    keep.sort(key=lambda f: f["c"])
    return [{"t": round(lo + f["c"] / rate, 3), "seconds": round(2 * f["half"] / rate, 2), "kind": f["kind"]} for f in keep]


def comes_back(frames, i, j, fps):
    """The picture before frames i..j is on screen again within 0.35 s."""
    if i < 1 or j + 1 >= len(frames):
        return False
    before, jump = frames[i - 1], max(gap(frames[i - 1], frames[k]) for k in range(i, min(j + 1, len(frames))))
    return min(gap(before, f) for f in frames[j + 1:j + 2 + round(0.35 * fps)]) < 0.35 * jump


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("--threshold", type=float, default=0.3)
    ap.add_argument("--start", type=float); ap.add_argument("--end", type=float); ap.add_argument("--json", type=output_path)
    ap.add_argument("--game-footage", action="store_true", help="hit flashes and shakes go to effects, not cuts")
    ap.add_argument("--merge-frames", type=int, default=2,
                    help="cuts within N frames collapse into one event (flashes/strobes fire on every frame)")
    a = ap.parse_args()
    fps = fps_of(a.video)
    raw = detect(a.video, a.threshold, a.start, a.end)
    cuts = []
    for c in raw:
        if cuts and c["t"] - cuts[-1]["last"] <= a.merge_frames / fps + 1e-6:
            cuts[-1]["last"] = c["t"]; cuts[-1]["frames"] += 1; cuts[-1]["kind"] = "flash"
            cuts[-1]["score"] = max(cuts[-1]["score"], c["score"])
        else:
            cuts.append(dict(c, last=c["t"], frames=1, kind="cut"))
    lo = a.start or 0.0
    hi = a.end or float(subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                        a.video], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout)
    effects = []
    if a.game_footage and cuts:
        frames, event = small_frames(a.video, a.start, a.end, fps), lambda t: round((t - lo) * fps)
        for c in cuts[:]:
            # a flash fires twice, going and coming back: the second event belongs to the first
            if effects and c["t"] - effects[-1] < 0.35 or comes_back(frames, event(c["t"]), event(c["last"]), fps):
                cuts.remove(c)
                if not effects or c["t"] - effects[-1] >= 0.35:
                    effects.append(c["t"])
    blends = dissolves(small_frames(a.video, a.start, a.end, RATE), small_frames(a.video, a.start, a.end, RATE, 160, 90, "gray"), RATE,
                       [(x - lo) * RATE for x in [c["t"] for c in cuts] + effects], lo)
    blends = [b for b in blends if lo + 0.5 < b["t"] < hi - 0.5]  # a fade in or out at the ends is not a change of shot
    edges = sorted([lo, hi] + [c["t"] for c in cuts] + [b["t"] for b in blends])
    shots = [round(b - a_, 3) for a_, b in zip(edges, edges[1:]) if b > a_]
    span = hi - lo
    stats = {"shots": len(shots), "cuts": len(cuts), "dissolves": len(blends), "effects": len(effects),
             "cuts_per_min": round(len(cuts) / span * 60, 1) if span else 0,
             "mean_shot": round(statistics.mean(shots), 3) if shots else 0,
             "median_shot": round(statistics.median(shots), 3) if shots else 0,
             "min_shot": min(shots) if shots else 0, "max_shot": max(shots) if shots else 0,
             "min_shot_frames": round(min(shots) * fps) if shots else 0}
    density = []
    w = 2.0; t = lo
    while t < hi:
        density.append({"t": round(t, 2), "cuts": sum(1 for c in cuts if t <= c["t"] < t + w)}); t += w
    out = {"video": a.video, "fps": round(fps, 3), "threshold": a.threshold, "range": [lo, round(hi, 3)],
           "cuts": cuts, "dissolves": blends, "effects": effects, "shots": shots, "stats": stats, "density": density}
    if a.json:
        json.dump(out, open(a.json, "w", encoding="utf-8"), indent=1)
    print(json.dumps(stats))
    print("cuts:", " ".join(f"{c['t']:.2f}" + ("*" if c["kind"] == "flash" else "") for c in cuts), "(* = flash)")
    if blends:
        print("dissolves:", " ".join(f"{b['t']:.2f}({b['kind']} {b['seconds']}s)" for b in blends))
    if effects:
        print("effects inside a shot:", " ".join(f"{t:.2f}" for t in effects))
    print("density/2s:", " ".join(str(d["cuts"]) for d in density))


if __name__ == "__main__":
    main()
