#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Inventory media files: duration, geometry, frame rate, colour tags, audio, and warnings an edit would trip on.

Usage:
  media_probe.py PATH [PATH ...] [--json out.json] [--md out.md] [--matrix bt601|bt709]
  media_probe.py TAKE.mov --expect-fps 60 [--expect-codec hevc]     the file that arrived is the one that was shot
  media_probe.py FOLDER --expect-files screen.mp4,webcam.mp4,audio.mp4   every source of the take is there
  media_probe.py TAKE.mp4 --capture [--expect-frames N] [--max-repeats 0.4]   the content of a recording, not its header
  media_probe.py FILE --patch X,Y,RRGGBB [--at 1.0]                 which colour matrix gives a pixel its known colour
PATH may be a file or a folder (searched recursively for video/audio/image files).
Warnings flag things that silently break edits: variable frame rate, HDR, BT.601 or untagged colour, rotation metadata,
odd dimensions, missing audio, very long files. Every file that needs re-encoding gets one conform command that fixes all
of it at the source's own nominal rate (a 60 fps phone file that averages 59.97 conforms at 60, never at a fixed 30).
--expect-*, --capture and --expect-files exit 1 with what was found: a phone's share sheet can turn 4K60 HEVC into 30 fps
H.264 on the way over, and recorders have reported success on a black file, on a take that opens on another window for
1.5 s, and on a dump missing 15% of its frames.
"""
import argparse, functools, json, os, re, shlex, subprocess, sys
from fractions import Fraction

from ffpin import FFMPEG, FFPROBE
from output_path import output_path

VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".ts", ".flv"}
AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff", ".bmp", ".svg"}


def ffprobe(path):
    """ffprobe's streams and format, read once per version of the file. None when it is not media."""
    if not os.path.exists(path):
        return None
    st = os.stat(path)
    return read_probe(str(path), st.st_mtime_ns, st.st_size)


@functools.lru_cache(maxsize=256)
def read_probe(path, _mtime, _size):
    r = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout else None


def rate(s):
    try:
        f = Fraction(s)
        return round(float(f), 3) if f else None
    except (ValueError, ZeroDivisionError, TypeError):
        return None


STANDARD = [Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30), Fraction(48), Fraction(50),
            Fraction(60000, 1001), Fraction(60), Fraction(120000, 1001), Fraction(120), Fraction(240)]


def nominal_rate(stream):
    """The rate the source was shot at, as a Fraction, from ffprobe's r_frame_rate and avg_frame_rate. r_frame_rate is
    right when it is a real camera rate; screen recorders and WebM report 1000 or 90000, and some phones report 120 for
    60, so then it is the average when that is a camera rate, else the whole standard rate just above it."""
    def number(key):
        try:
            return Fraction(stream.get(key) or 0)
        except (ValueError, ZeroDivisionError):
            return Fraction(0)
    r, avg = number("r_frame_rate"), number("avg_frame_rate") or number("r_frame_rate")
    near = min(STANDARD, key=lambda s: abs(s - r))
    if r and abs(near - r) < Fraction(1, 100) and not (near > 60 and avg < Fraction(61)):
        return near
    exact = next((s for s in STANDARD if abs(s - avg) < Fraction(1, 200)), None)
    return exact or next((s for s in STANDARD if s.denominator == 1 and s >= avg * Fraction(999, 1000)), avg)


HDR = {"arib-std-b67": "HLG", "smpte2084": "PQ"}
SD_MATRIX = {"smpte170m", "bt470bg", "smpte240m"}


def colour(v, matrix=None):
    """(what the picture is, the filter that makes it BT.709 or ""). `matrix` settles an untagged file."""
    pix, space = v.get("pix_fmt") or "", v.get("color_space") or "unknown"
    transfer, primaries = v.get("color_transfer") or "unknown", v.get("color_primaries") or "unknown"
    wide = primaries == "bt2020" or space.startswith("bt2020")
    if transfer in HDR or wide and transfer in ("unknown", "reserved"):
        t = transfer if transfer in HDR else "arib-std-b67"  # phones signal HLG outside the tags; PQ sets them
        # Tags set first, so a file with one missing converts too instead of failing.
        return (HDR.get(transfer, "wide colour with no transfer tag, read as HLG"),
                f"setparams=color_primaries=bt2020:color_trc={t}:colorspace=bt2020nc:range=tv,"
                "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
                "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    if pix.startswith(("gbr", "rgb", "bgr", "0rgb", "0bgr", "argb", "abgr")):
        return "RGB", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"
    known = space not in ("unknown", "reserved")
    is601 = matrix == "bt601" if matrix else space in SD_MATRIX if known else (v.get("height") or 0) <= 576
    if is601:
        return ("BT.601" if known or matrix else "untagged at SD size, read as BT.601",
                "scale=in_color_matrix=bt601:out_color_matrix=bt709:flags=bicubic+accurate_rnd+full_chroma_int,format=yuv420p")
    return "" if known or matrix else "untagged", ""


def conform_command(path, v, rate, matrix=None, streams=1):
    """One command that fixes the rate, the colour and odd dimensions, at the source's nominal rate."""
    stem = os.path.splitext(path)[0]
    vf = [f for f in (colour(v, matrix)[1],) if f]
    if (v.get("width") or 0) % 2 or (v.get("height") or 0) % 2:
        vf.append("crop=trunc(iw/2)*2:trunc(ih/2)*2")
    args = [FFMPEG.replace("\\", "/"), "-i", path.replace("\\", "/"), "-map", "0:v:0", "-map", "0:a:0?" if streams < 2 else "0:a",
            "-fps_mode", "cfr", "-r", str(rate), *(["-vf", ",".join(vf)] if vf else []), "-c:v", "libx264", "-crf", "16",
            "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-c:a", "aac", "-b:a", "256k", stem.replace("\\", "/") + ".conform.mp4"]
    return " ".join(shlex.quote(a) if re.search(r"[^\w@%+=:,./*-]", a) else a for a in args)


def probe(path, matrix=None):
    info = {"path": path, "bytes": os.path.getsize(path), "warnings": []}
    ext = os.path.splitext(path)[1].lower()
    d = ffprobe(path)
    if d is None:
        info["kind"] = "unreadable"; info["warnings"].append("ffprobe could not read this file")
        return info
    fmt = d.get("format", {})
    info["duration"] = round(float(fmt.get("duration", 0) or 0), 3)
    info["container"] = fmt.get("format_name")
    vs = [s for s in d["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")]
    aus = [s for s in d["streams"] if s["codec_type"] == "audio"]
    info["kind"] = "image" if ext in IMAGE else ("video" if vs else ("audio" if aus else "other"))
    if vs:
        v = vs[0]
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = int(sd["rotation"])
        rot = rot or int((v.get("tags") or {}).get("rotate", 0) or 0)
        info["video"] = {
            "codec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"),
            "fps": rate(v.get("avg_frame_rate")), "r_fps": rate(v.get("r_frame_rate")),
            "pix_fmt": v.get("pix_fmt"), "color_primaries": v.get("color_primaries"),
            "color_transfer": v.get("color_transfer"), "color_space": v.get("color_space"),
            "rotation": rot, "bit_rate": int(v["bit_rate"]) if v.get("bit_rate") else None,
            "frames": int(v["nb_frames"]) if v.get("nb_frames", "").isdigit() else None,
        }
        vi = info["video"]
        if info["kind"] == "video":
            nominal = nominal_rate(v)
            vi["nominal_fps"] = str(nominal)
            # Drift over the whole file, not the average rate alone: 59.975 for 60 loses 0.18 s in seven minutes.
            length = float(v.get("duration") or info["duration"] or 0)
            drift = abs(length - vi["frames"] / float(nominal)) if vi["frames"] and nominal else 0
            fix = False
            if (vi["fps"] and vi["r_fps"] and abs(vi["fps"] - vi["r_fps"]) > 0.05) or drift > 1.5 / float(nominal or 30):
                info["warnings"].append(f"variable frame rate (avg {vi['fps']}, nominal {float(nominal):g}): conform to CFR before editing")
                fix = True
            what, vf = colour(v, matrix)
            if vf:
                info["warnings"].append(f"{what} colour: convert to BT.709 (retagging alone shifts it)")
                fix = True
            elif what:
                info["warnings"].append("untagged colour: read as BT.709 at this size; check a pixel you know with --patch, and "
                                        "pass --matrix bt601 when it is")
                fix = True
            if fix or (vi["width"] or 0) % 2 or (vi["height"] or 0) % 2:
                info["conform"] = conform_command(path, v, nominal, matrix, len(aus))
            if not aus:
                info["warnings"].append("no audio stream")
            if info["duration"] > 1800:
                info["warnings"].append("longer than 30 min: work from proxies and transcripts, not frames")
        if rot:
            info["warnings"].append(f"rotation metadata {rot}°: frames extract unrotated unless the tool honours it")
        if (vi["width"] or 0) % 2 or (vi["height"] or 0) % 2:
            info["warnings"].append("odd dimensions: H.264 needs even width/height")
    if aus:
        a = aus[0]
        info["audio"] = {"codec": a.get("codec_name"), "channels": a.get("channels"),
                         "sample_rate": int(a["sample_rate"]) if a.get("sample_rate") else None,
                         "streams": len(aus)}
        if len(aus) > 1:
            info["warnings"].append(f"{len(aus)} audio streams: pick one explicitly (-map 0:a:N)")
    return info


def walk(paths):
    out, empty = [], []
    for p in paths:
        if os.path.isdir(p):
            here = len(out)
            for root, _, files in os.walk(p):
                for f in sorted(files):
                    if os.path.splitext(f)[1].lower() in VIDEO | AUDIO | IMAGE:
                        out.append(os.path.join(root, f))
            if len(out) == here:
                empty.append(f"{p}: no video, audio or picture in it. Copy the footage there")
        elif os.path.exists(p):
            out.append(p)
        else:
            empty.append(f"{p}: no such file or folder. Check the path, or copy the footage there")
    if empty:
        again = "uv run " + shlex.join([os.path.abspath(__file__), *sys.argv[1:]])
        raise SystemExit("\n".join(f"media_probe: {e}, then: {again}" for e in empty))
    return out


def hms(t):
    t = int(round(t)); return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def check_expected(items, fps, codec):
    """What arrived against what was shot."""
    out = []
    for i in items:
        v = i.get("video")
        if not v:
            continue
        got = float(Fraction(v.get("nominal_fps") or 0))
        if fps and (abs(got - fps) > 0.1 or (v["fps"] or 0) < fps * 0.95):
            out.append(f"{i['path']}: {v['fps']} fps ({v['frames']} frames), expected {fps:g}")
        if codec and v["codec"] != codec:
            out.append(f"{i['path']}: codec {v['codec']}, expected {codec}")
    if out:
        out.append("The file was converted on its way here, or shot in another mode. From an iPhone: Photos > Share > Export "
                   "Unmodified Original > save to Files, then send the file from Files.")
    return out


def check_capture(path, expect_frames=None, max_repeats=0.4):
    """Judge a recording by its picture: black, a different scene at the start, repeated frames, frames missing."""
    err = subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-i", path, "-an", "-vf",
                          "scale=320:-2,split[a][b];[a]blackdetect=d=0.05:pix_th=0.06,select='lt(t,2)*gt(scene,0.25)',"
                          "metadata=print,nullsink;[b]mpdecimate,showinfo=checksum=0",
                          "-fps_mode", "passthrough", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    v = next(s for s in ffprobe(path)["streams"] if s["codec_type"] == "video")
    count = subprocess.run([FFPROBE, "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                            "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True, encoding="utf-8").stdout
    total = int(re.search(r"\d+", count).group())
    length = float(v.get("duration") or ffprobe(path)["format"].get("duration") or 0)
    black = [(float(a), float(b)) for a, b in re.findall(r"black_start:\s*([\d.]+) black_end:\s*([\d.]+)", err)]
    scenes = [float(t) for t in re.findall(r"pts_time:([\d.]+)\s*\n[^\n]*lavfi\.scene_score", err)]
    new = [round(float(t) * total / length) for t in re.findall(r"showinfo.*?pts_time:([\d.]+)", err)] if length else []
    # Repeats count while something moves (a new picture at least every fifth frame); a screen that rests may repeat.
    steps = [b - a for a, b in zip(new, new[1:]) if b - a <= 5]
    out = []
    dark = sum(b - a for a, b in black)
    if length and dark > 0.95 * length:
        out.append(f"black from start to end ({length:.2f} s)")
    elif black and black[0][0] < 0.1:
        out.append(f"black until {black[0][1]:.2f} s: trim the start to there")
    if scenes:
        out.append(f"another scene until {scenes[-1]:.2f} s: trim the start to there")
    repeats = 1 - len(steps) / sum(steps) if sum(steps) >= 10 else 0
    if repeats > max_repeats:
        out.append(f"{repeats:.0%} of the frames repeat the one before while the picture moves (limit {max_repeats:.0%}): it was "
                   f"recorded at about {len(steps) / sum(steps) * total / length:.0f} fps")
    if expect_frames and abs(total - expect_frames) > 1:
        out.append(f"{total} frames, {expect_frames} expected ({(expect_frames - total) / expect_frames:.1%} missing)")
    return out


def audio_levels(path, streams):
    """Peak level of each audio stream: a silent mic, or desktop sound that leaked into it, shows here."""
    out = []
    for n in range(streams):
        err = subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-i", path, "-map", f"0:a:{n}", "-af", "volumedetect", "-f", "null",
                              "-"], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
        m = re.search(r"max_volume: (-?[\d.]+|-inf)", err)
        out.append(f"audio {n + 1}: peak {m.group(1) if m else '?'} dB")
    return out


def check_patch(path, spec, at):
    """Decode one pixel's stored values with both matrices; the one nearer the known colour is the file's."""
    x, y, rgb = spec.split(",")
    want = [int(rgb.lstrip("#")[k:k + 2], 16) for k in (0, 2, 4)]
    raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-ss", str(at), "-i", path, "-frames:v", "1", "-vf",
                          f"format=yuv444p,crop=1:1:{x}:{y}", "-f", "rawvideo", "-"], capture_output=True).stdout
    if len(raw) < 3:
        raise SystemExit(f"media_probe: no picture at {at} s, {x},{y}")
    luma, cb, cr = (raw[0] - 16) / 219, (raw[1] - 128) / 224, (raw[2] - 128) / 224
    best = {}
    for name, kr, kb in (("bt601", 0.299, 0.114), ("bt709", 0.2126, 0.0722)):
        red, blue = luma + 2 * (1 - kr) * cr, luma + 2 * (1 - kb) * cb
        green = (luma - kr * red - kb * blue) / (1 - kr - kb)
        got = [round(min(max(c, 0), 1) * 255) for c in (red, green, blue)]
        best[name] = max(abs(g - w) for g, w in zip(got, want))
        print(f"{name}: {'%02x%02x%02x' % tuple(got)}, off by {best[name]} at most")
    print(f"--matrix {min(best, key=best.get)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+"); ap.add_argument("--json", type=output_path); ap.add_argument("--md", type=output_path)
    ap.add_argument("--matrix", choices=["bt601", "bt709"], help="the colour matrix of an untagged file (see --patch)")
    ap.add_argument("--expect-fps", type=float); ap.add_argument("--expect-codec")
    ap.add_argument("--expect-files", help="names every take folder must hold, e.g. screen.mp4,webcam.mp4,audio.mp4")
    ap.add_argument("--capture", action="store_true", help="look at the recording itself: black, wrong start, repeats, frame count")
    ap.add_argument("--expect-frames", type=int); ap.add_argument("--max-repeats", type=float, default=0.4, help="with --capture: largest share of repeated frames in motion")
    ap.add_argument("--patch", help="X,Y,RRGGBB: a pixel whose colour you know"); ap.add_argument("--at", type=float, default=0.0)
    a = ap.parse_args()
    if a.patch:
        return check_patch(a.paths[0], a.patch, a.at)
    items = [probe(p, a.matrix) for p in walk(a.paths)]
    found = check_expected(items, a.expect_fps, a.expect_codec)
    for folder in a.paths if a.expect_files else []:
        missing = [n for n in a.expect_files.split(",") if not os.path.exists(os.path.join(folder, n.strip()))]
        found += [f"{folder}: no {n}" for n in missing]
    if a.capture:
        for i in items:
            if i["kind"] == "video":
                found += [f"{i['path']}: {x}" for x in check_capture(i["path"], a.expect_frames, a.max_repeats)]
                i["levels"] = audio_levels(i["path"], (i.get("audio") or {}).get("streams", 0))
                print(f"{i['path']}: " + "; ".join(i["levels"] or ["no audio"]))
    total = sum(i.get("duration", 0) for i in items if i["kind"] in ("video", "audio"))
    lines = [f"# Media inventory: {len(items)} files, {hms(total)} of audio/video, "
             f"{sum(i['bytes'] for i in items) / 1e9:.2f} GB", "",
             "| file | kind | duration | video | audio | warnings |", "|---|---|---|---|---|---|"]
    for i in items:
        v = i.get("video") or {}; au = i.get("audio") or {}
        vs = f"{v.get('width')}x{v.get('height')} {v.get('fps') or ''}fps {v.get('codec')}" if v else ""
        ass = f"{au.get('codec')} {au.get('channels')}ch {au.get('sample_rate')}" if au else ""
        lines.append(f"| {os.path.relpath(i['path'])} | {i['kind']} | {hms(i.get('duration', 0))} | {vs} | {ass} | "
                     f"{'; '.join(i['warnings'])} |")
    fixes = [i for i in items if i.get("conform")]
    if fixes:
        lines += ["", "Conform:", "", "```bash", *[i["conform"] for i in fixes], "```"]
    md = "\n".join(lines) + "\n"
    if a.json:
        json.dump(items, open(a.json, "w", encoding="utf-8"), indent=1)
    if a.md:
        open(a.md, "w", encoding="utf-8").write(md)
    if not a.json and not a.md:
        print(md)
    else:
        for i in fixes:
            print("conform:", i["conform"])
        print(f"{len(items)} files, {hms(total)}; warnings on {sum(1 for i in items if i['warnings'])}")
    for f in found:
        print("FINDING", f)
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
