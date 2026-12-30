#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-video-checks>=1.1.2"]
# ///
"""Objective QA on the encoded file: the defects eyes and ears miss in a quick watch.

Usage:
  av_qa.py RENDER.mp4 [--expect-fps 60] [--expect-size 1920x1080] [--expect-duration 15.0] [--expect-frames 900]
           [--max-seconds 60] [--max-mb 100] [--require-content-ends]
           [--allow-black 0:0.5] [--allow-freeze 12.0:14.5] [--allow-silence 38:40] [--plan qa/plan.json]
           [--voice words.json --voice-offset 0.0] [--mix sound/mix.wav] [--must-differ OTHER.mp4]
           [--json qa.json] [--md qa.md]

Errors (exit 1, one "- ERROR" line each):
  decode      a file that is damaged or cut off: ffmpeg logged an error, or did not end well
  container   fps, size, duration, frame count, length and weight against what was asked; audio and video of different
              length; H.264 in a pixel format players reject
  picture     black frames; a picture that stands still for more than --max-hold s (2.0); an opening or closing frame that
              is only a smooth background (floors: 0.0005 edge density, 0.005 foreground share; two bare-background
              openings measured 0.0 and 0.0, a finished hook frame 0.074)
  sound       clicks (sample jumps far above the local norm, typical at bad joins); more than --max-silence s (2.0) of
              silence
  --voice     the words that should be spoken, with their times: no audio track, a voice under -50 dBFS over all of them,
              or 1.5 s or more of speech time that is silent
  --mix       the mix that should be in the file: its offset is measured in five windows from start to end by
              correlation; over 40 ms anywhere, or a window that does not hold the mix at all, is an error. Equal stream
              lengths prove nothing here: a file whose middle slipped 100 ms has them.
  --must-differ  two takes that should show a difference (an A/B pair): identical pictures at every sampled time
Planned black, holds, fades and quiet are facts of the edit: the beat sheet holds them ("planned"), verify_report.py
passes them with --plan, and --allow-* gives the same ranges by hand (start:end, comma-separated).
Dark designs: keep --black-ratio at 0.998+ or every minimalist frame reads black.
This is one gate of several. `verify_report.py RENDER.mp4` runs them all and is what says PASS.
"""
import argparse, json, os, re, subprocess, sys

import numpy as np
import uppercut_video_checks as vc

from ffpin import FFMPEG, FFPROBE
from output_path import output_path


RATE = 48000


def run(args):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")


def ranges(spec):
    out = []
    for part in (spec or "").split(","):
        if part.strip():
            s, e = part.split(":"); out.append((float(s), float(e)))
    return out


def allowed(s, e, allow):
    return any(s >= a - 0.05 and e <= b + 0.05 for a, b in allow)


def probe(path):
    d = json.loads(run([FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path]).stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    au = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    num, den = (v["r_frame_rate"].split("/") if v else ("0", "1"))
    return {"duration": float(d["format"]["duration"]),
            "video": {"codec": v["codec_name"], "size": f"{v['width']}x{v['height']}", "fps": round(float(num) / float(den), 3),
                      "pix_fmt": v.get("pix_fmt"), "duration": float(v.get("duration", 0) or 0),
                      "color_primaries": v.get("color_primaries")} if v else None,
            "audio": {"codec": au["codec_name"], "sample_rate": int(au["sample_rate"]), "channels": au["channels"],
                      "duration": float(au.get("duration", 0) or 0)} if au else None}


def frame_count(path):
    out = run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
               "-of", "csv=p=0", path]).stdout.strip().strip(",")
    return int(out or 0)


def intervals(err, key):
    s = [float(x) for x in re.findall(rf"{key}_start:\s*(-?[\d.]+)", err)]
    e = [float(x) for x in re.findall(rf"{key}_end:\s*(-?[\d.]+)", err)]
    return list(zip(s, e + [None] * (len(s) - len(e))))


def read_frame(path, timestamp, width=256):
    """Read one scaled RGB frame so the content gate stays independent of image packages."""
    r = subprocess.run(
        [FFMPEG, "-nostdin", "-hide_banner", "-v", "error", "-ss", f"{timestamp:.3f}", "-i", path,
         "-an", "-frames:v", "1", "-vf", f"scale={width}:-2", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
        capture_output=True,
    )
    if r.returncode:
        detail = r.stderr.decode(errors="replace").strip()
        raise RuntimeError(detail or f"ffmpeg exited {r.returncode}")
    raw = np.frombuffer(r.stdout, dtype=np.uint8)
    row = width * 3
    if raw.size == 0 or raw.size % row:
        raise RuntimeError(f"ffmpeg returned an incomplete RGB frame ({raw.size} bytes)")
    return raw.reshape((-1, width, 3))


def frame_content(frame):
    """Measure sharp detail, separating a foreground hook from a smooth background plane."""
    gray = np.dot(frame[..., :3].astype(np.float32), [0.299, 0.587, 0.114])
    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return {"edge_density": 0.0, "foreground_share": 0.0}
    gx, gy = np.abs(np.diff(gray, axis=1)), np.abs(np.diff(gray, axis=0))
    edge_density = float((np.count_nonzero(gx > 18) + np.count_nonzero(gy > 18)) / (gx.size + gy.size))
    center = gray[1:-1, 1:-1]
    local = (gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:]) / 4
    foreground_share = float(np.mean(np.abs(center - local) > 10))
    return {"edge_density": edge_density, "foreground_share": foreground_share}


def content_end_report(path, duration, fps, edge_floor, foreground_floor, planned=()):
    """Check the opening and final decoded frames against the measured minimum detail floors. A planned fade or black at
    either end moves the point to the first (or last) frame outside it."""
    step = max(1.0 / fps, 0.05) if fps else 0.05
    first, last = 0.0, max(0.0, duration - step)
    for a, b in sorted(planned):
        if a <= first + step and b < duration:
            first = max(first, b)
    for a, b in sorted(planned, reverse=True):
        if b >= last - step and a > 0:
            last = min(last, max(0.0, a - step))
    points = [("opening", first), ("closing", last)]
    result = {"thresholds": {"edge_density": edge_floor, "foreground_share": foreground_floor}, "frames": []}
    for label, timestamp in points:
        metrics = frame_content(read_frame(path, timestamp))
        failures = []
        if metrics["edge_density"] < edge_floor:
            failures.append(f"edge density {metrics['edge_density']:.5f} < {edge_floor:.5f}")
        if metrics["foreground_share"] < foreground_floor:
            failures.append(f"foreground share {metrics['foreground_share']:.5f} < {foreground_floor:.5f}")
        result["frames"].append({"frame": label, "time": round(timestamp, 3), **metrics,
                                 "ok": not failures, "detail": "; ".join(failures) or "content detail present"})
    result["ok"] = all(item["ok"] for item in result["frames"])
    return result


def load_words(path, offset=0.0):
    """[(start, end, text)] from a word array, faster-whisper JSON, or a narration.json with timed sentences."""
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    if isinstance(d, dict) and "sentences" in d:
        words = [(s["start"], s["end"], s["text"]) for s in d["sentences"]]
    elif isinstance(d, dict):
        words = [(w[0], w[1], w[2].strip()) for s in d["segments"] for w in s.get("words") or []]
    else:
        words = [(w["start"], w["end"], w["text"]) for w in d]
    return [(a + offset, b + offset, t) for a, b, t in words]


def same_picture(a, b, duration, count=8):
    """Times at which two takes were compared, and whether every one of them is the same picture."""
    times = [duration * (k + 0.5) / count for k in range(count)]
    return all(np.array_equal(x, y) for t in times for x, y in [(read_frame(a, t), read_frame(b, t))] if x.shape == y.shape)


def decode_faults(decoded):
    """What says that the file did not decode whole. ffmpeg skips what it cannot read and still exits 0 on a file that was
    cut in half, so its error lines count too (-loglevel level+info marks them)."""
    errors = [re.sub(r"\[[^\]]*\] ?", "", line).strip() for line in decoded.stderr.splitlines()
              if re.search(r"\[(error|fatal|panic)\]", line)]
    if not errors and not decoded.returncode:
        return []
    return [f"damaged or cut off: {errors[0] if errors else f'ffmpeg exited {decoded.returncode}'}"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("--expect-fps", type=float); ap.add_argument("--expect-size")
    ap.add_argument("--expect-duration", type=float); ap.add_argument("--allow-black"); ap.add_argument("--allow-freeze")
    ap.add_argument("--allow-silence"); ap.add_argument("--min-silence", type=float, default=0.8)
    ap.add_argument("--require-content-ends", action="store_true",
                    help="fail when the opening or closing frame is only a smooth background")
    ap.add_argument("--content-edge-floor", type=float, default=0.0005)
    ap.add_argument("--content-share-floor", type=float, default=0.005)
    ap.add_argument("--black-ratio", type=float, default=0.998,
                    help="share of near-black pixels that makes a frame 'black' (dark designs need >= 0.998)")
    ap.add_argument("--max-hold", type=float, default=2.0, help="longest still picture outside a planned hold (s)")
    ap.add_argument("--max-silence", type=float, default=2.0, help="longest silence outside planned quiet (s)")
    ap.add_argument("--expect-frames", type=int); ap.add_argument("--max-seconds", type=float); ap.add_argument("--max-mb", type=float)
    ap.add_argument("--plan", help="JSON list of planned black, fade, hold and silence ranges")
    ap.add_argument("--voice", help="the words that should be heard, with times"); ap.add_argument("--voice-offset", type=float, default=0.0)
    ap.add_argument("--mix", help="the mix that should be in the file"); ap.add_argument("--max-offset-ms", type=float, default=40.0)
    ap.add_argument("--must-differ", help="another take whose picture has to differ from this one")
    ap.add_argument("--json", type=output_path); ap.add_argument("--md", type=output_path)
    a = ap.parse_args()
    info = probe(a.video)
    plan = []
    if a.plan:
        with open(a.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
    planned = lambda *kinds: [(p["from"], p["to"]) for p in plan if p["kind"] in kinds and "from" in p]
    ok_black = ranges(a.allow_black) + planned("black", "fade")
    ok_still = ranges(a.allow_freeze) + planned("hold", "black", "fade", "blank")
    ok_quiet = ranges(a.allow_silence) + planned("silence")
    decoded = run([FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "level+info", "-i", a.video, "-vf",
                   f"blackdetect=d=0.03:pic_th={a.black_ratio}:pix_th=0.06,freezedetect=n=0.001:d=0.5", "-af",
                   f"silencedetect=n=-50dB:d={a.min_silence}", "-f", "null", "-"])
    err = decoded.stderr
    black, freeze, silence = intervals(err, "black"), intervals(err, "freeze"), intervals(err, "silence")
    issues, notes = decode_faults(decoded), []
    fix = lambda e: e if e is not None else info["duration"]
    for s, e in black:
        if not allowed(s, fix(e), ok_black):
            issues.append(f"black frames {s:.2f}-{fix(e):.2f}s")
    for s, e in freeze:
        if not allowed(s, fix(e), ok_still):
            (issues if fix(e) - s > a.max_hold else notes).append(
                f"still picture {s:.2f}-{fix(e):.2f}s ({fix(e) - s:.1f}s)")
    for s, e in silence:
        if info["audio"] and not allowed(s, fix(e), ok_quiet):
            (issues if fix(e) - s > a.max_silence else notes).append(f"silence {s:.2f}-{fix(e):.2f}s ({fix(e) - s:.1f}s)")
    v, au = info["video"], info["audio"]
    content_ends = {"required": a.require_content_ends, "ok": None}
    if a.require_content_ends:
        if not v:
            content_ends.update({"ok": False, "error": "no video stream"})
            issues.append("content ends unavailable: no video stream")
        else:
            try:
                content_ends = {"required": True, **content_end_report(
                    a.video, info["duration"], v["fps"], a.content_edge_floor, a.content_share_floor, ok_black)}
                for item in content_ends["frames"]:
                    if not item["ok"]:
                        issues.append(f"{item['frame']} frame is background-only: {item['detail']}")
            except RuntimeError as exc:
                content_ends.update({"ok": False, "error": str(exc)})
                issues.append(f"content ends unavailable: {exc}")
    if a.expect_fps and v and abs(v["fps"] - a.expect_fps) > 0.01:
        issues.append(f"fps {v['fps']} != {a.expect_fps}")
    if a.expect_size and v and v["size"] != a.expect_size:
        issues.append(f"size {v['size']} != {a.expect_size}")
    if a.expect_duration and abs(info["duration"] - a.expect_duration) > 0.05:
        issues.append(f"duration {info['duration']:.3f}s != {a.expect_duration}s")
    if v and au and v["duration"] and au["duration"] and abs(v["duration"] - au["duration"]) > 0.05:
        issues.append(f"audio {au['duration']:.3f}s vs video {v['duration']:.3f}s (truncated or padded track)")
    if v and v.get("pix_fmt") not in ("yuv420p", None) and v["codec"] == "h264":
        issues.append(f"pix_fmt {v['pix_fmt']}: many players and platforms expect yuv420p for H.264")
    if a.expect_frames and frame_count(a.video) != a.expect_frames:
        issues.append(f"{frame_count(a.video)} frames, {a.expect_frames} expected")
    if a.max_seconds and info["duration"] > a.max_seconds + 0.05:
        issues.append(f"{info['duration']:.2f}s long; the limit is {a.max_seconds:g}s")
    mb = os.path.getsize(a.video) / 1e6
    if a.max_mb and mb > a.max_mb:
        issues.append(f"{mb:.1f} MB; the limit is {a.max_mb:g} MB")
    y = vc.samples(a.video, RATE, ffmpeg=FFMPEG) if au else np.zeros(0, np.float32)
    voice, mixed, offsets = [], [], []
    if a.voice:
        voice = [f.text for f in vc.missing_voice(y, RATE, load_words(a.voice, a.voice_offset))] if au else \
            ["the voice is missing: the file has no audio track"]
    if a.mix and au:
        low = 8000   # enough to line two sounds up to under a millisecond
        offsets = vc.mix_offsets(vc.samples(a.video, low, ffmpeg=FFMPEG), vc.samples(a.mix, low, ffmpeg=FFMPEG), low)
        mixed = [f.text for f in vc.mix_faults(offsets, limit_ms=a.max_offset_ms)]
    elif a.mix:
        mixed = ["the mix is missing: the file has no audio track"]
    if a.must_differ and same_picture(a.video, a.must_differ, info["duration"]):
        issues.append(f"every sampled frame is identical to {os.path.basename(a.must_differ)}: the setting under test did nothing")
    p = vc.clicks(y, RATE)
    issues += [f"audio click/pop near {t:.3f}s" for t in p]
    faults = {"av-qa": issues, "voice": voice, "mix": mixed}   # one list per gate of verify_report.py
    issues = issues + voice + mixed
    report = {"file": a.video, "probe": info, "black": black, "freeze": freeze, "silence": silence, "pops": p,
              "content_ends": content_ends, "faults": faults, "mix_offsets": offsets, "errors": issues, "notes": notes, "ok": not issues}
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1)
    content_status = "-" if not a.require_content_ends else ("detail present" if content_ends.get("ok") else "background only")
    md = [f"# AV QA: {os.path.basename(a.video)}", "", f"- probe: {json.dumps(info)}",
          f"- black: {black or 'none'}", f"- freeze: {freeze or 'none'}", f"- silence (>{a.min_silence}s): {silence or 'none'}",
          f"- pops: {p or 'none'}", f"- content ends: {content_status}", "", f"{len(issues)} errors", ""] + \
         [f"- note {n}" for n in notes] + [f"- ERROR {i}" for i in issues]
    if a.md:
        open(a.md, "w", encoding="utf-8").write("\n".join(md) + "\n")
    md += [""] + ([f"mix offset: " + ", ".join(f"{ms:+.0f} ms at {t:.0f}s" for t, ms, _ in offsets)] if offsets else [])
    print("\n".join(md))
    print(f"all gates for this file: uv run {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'verify_report.py')} {a.video}")
    sys.exit(0 if not issues else 1)


if __name__ == "__main__":
    main()
