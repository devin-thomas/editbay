#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-subprocess-runner>=1.1.1", "uppercut-revisioned-file>=1.0.0", "uppercut-ffmpeg-loudness>=1.1.0"]
# ///
"""Put the mastered mix back into a render: the picture is copied frame for frame, the audio is encoded once.

Why: a render lowers a mix whose peaks pass its ceiling. Measured 2026-12-26 on six 6 s mixes: at or under -1.0 dBTP a
mix came through within 0.1 LU on HyperFrames 0.8.79 and 0.10.75; with peaks at 0 to +1 dBTP, 0.8.79 turned the whole
mix down by 1.5 to 1.9 LU and 0.10.75 limited the peaks, 0.2 to 0.6 LU quieter. This puts the finished mix back, checks
the encoded file, and is the last audio step after every render.

Usage:
  remux_audio.py RENDER.mp4 MIX.wav --out FINAL.mp4 [--target -14 --tp -1.0] [--bitrate 320k]
  remux_audio.py RENDER.mp4 [MIX.wav] --master --target -14 --out FINAL.mp4
The audio is made exactly as long as the picture (silence added or the end cut, and said so); the picture keeps every
frame, and a different frame count fails. AAC can push true peak up, so a file over --tp is encoded again from the mix
with its transients limited.
--master is for audio that is not at its level yet (the render's own sound when no mix is given). In this order: fit to
the picture, loudness to target under the ceiling (loudness.py's normalize), one AAC encode, and a measurement of the
encoded file. Another try starts from the unencoded audio, so the sound goes through AAC once.
When RENDER.render.json is there (hf.py render writes it) and the project has changed since, or the render failed or was
cut short, the render is made again first (hf.py refresh).
Exit 1 when the delivered file misses the target (1.0 LU, 0.5 LU with --master), the ceiling, or a frame.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

from ffpin import FFMPEG, FFPROBE
from loudness import measure, normalize
from output_path import output_path

RATE = 48000


def stream(path, which, entry):
    return subprocess.run([FFPROBE, "-v", "error", "-select_streams", which, "-count_packets", "-show_entries", f"stream={entry}",
                           "-of", "csv=p=0", path], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip().strip(",")


def frames(path):
    return int(re.sub(r"\D", "", stream(path, "v:0", "nb_read_packets")) or 0)


def seconds(path, which):
    text = stream(path, which, "duration")
    if text and text != "N/A":
        return float(text)
    if which == "v:0":  # Matroska keeps no duration per stream
        top, bottom = map(int, stream(path, which, "avg_frame_rate").split("/"))
        return frames(path) * bottom / top
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True,
                         text=True, encoding="utf-8", errors="replace").stdout
    return float(out or 0)


def fit(length):
    """Filters that make the audio exactly length seconds long."""
    return f"aresample={RATE},apad,atrim=end_sample={round(length * RATE)}"


def encode(render, mix, out, bitrate, length, limit_db=None):
    """The picture copied and the audio exactly as long, as AAC at bitrate, or unencoded without one."""
    chain = fit(length)
    if limit_db is not None:
        chain = f"alimiter=limit={10 ** (limit_db / 20):.4f}:attack=1:release=30:level=disabled:latency=1," + chain
    codec = ["-c:a", "aac", "-b:a", bitrate] if bitrate else ["-c:a", "pcm_f32le"]
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", render, "-i", mix, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                    "-af", chain, *codec, "-ar", str(RATE), "-movflags", "+faststart", out], check=True)


def put_back(render, mix, out, bitrate, length, ceiling):
    """The mix as it is, limited only if AAC takes its peaks over the ceiling. The measured result."""
    encode(render, mix, out, bitrate, length)
    m, limit = measure(out), None
    for _ in range(3):
        if m.true_peak <= ceiling:
            break
        # AAC overshoots sharp transients (hot, near-square drum hits) far more than their level, and a whole-mix gain
        # trim can make it worse: a vlog mix at -2.1 dBTP encoded at 160k to -0.9 dBTP, then to +1.5 dBTP after a
        # 0.2 dB trim, and the old trim loop took the copy to -17.3 LUFS. Limit the transients instead (a limit 3 dB
        # under the ceiling gave -1.1 dBTP at -15.0 LUFS), 1 dB lower on each further pass.
        limit = ceiling - 3.0 if limit is None else limit - 1.0
        encode(render, mix, out, bitrate, length, limit)
        m = measure(out)
    if limit is not None:
        print(f"limited transients at {limit:.1f} dBFS for the AAC true peak")
    return m


def master(render, mix, out, length, target, ceiling):
    """Fit the audio to the picture without encoding it, then loudness.py's normalize: to target, one encode, measured."""
    with tempfile.TemporaryDirectory() as work:
        fitted = os.path.join(work, "fitted.mov")
        encode(render, mix, fitted, None, length)
        source = measure(fitted)
        result = normalize(fitted, out, target, ceiling, mode="auto", bitrate=320_000)
    print(f"mastered from {source.integrated:.1f} LUFS, {source.true_peak:.1f} dBTP ({result.mode} mode)")
    return result.after


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("render"); ap.add_argument("mix", nargs="?"); ap.add_argument("--out", type=output_path, required=True)
    ap.add_argument("--master", action="store_true", help="bring the audio to --target (default -14) before the one encode")
    ap.add_argument("--target", type=float); ap.add_argument("--tp", type=float, default=-1.0)
    ap.add_argument("--bitrate", default="320k")
    a = ap.parse_args()
    if not a.mix and not a.master:
        ap.error("name the mix, or use --master to master the render's own sound")
    if os.path.exists(a.render + ".render.json"):
        import hf_render
        code = hf_render.refresh(a.render, need_pin=False)
        if code:
            return code
    a.target = -14.0 if a.master and a.target is None else a.target
    mix = a.mix or a.render
    length, had = seconds(a.render, "v:0"), seconds(mix, "a:0")
    if abs(had - length) > 0.001:
        print(f"the audio is {had:.3f} s and the picture {length:.3f} s: " + (f"added {length - had:.3f} s of silence" if had < length
              else f"left out the last {had - length:.3f} s"))
    m = (master(a.render, mix, a.out, length, a.target, a.tp) if a.master else
         put_back(a.render, mix, a.out, a.bitrate, length, a.tp))
    want, got, sound = frames(a.render), frames(a.out), seconds(a.out, "a:0")
    faults = []
    if got != want:
        faults.append(f"{got} frames, the render has {want}")
    if abs(sound - length) > 0.002:
        faults.append(f"audio {sound:.3f} s, picture {length:.3f} s")
    if m.true_peak > a.tp:
        faults.append(f"true peak {m.true_peak:.1f} dBTP is over {a.tp:g}")
    if a.target is not None and abs(m.integrated - a.target) > (0.5 if a.master else 1.0):
        faults.append(f"{m.integrated:.1f} LUFS, target {a.target:g}"
                      + ("" if a.master else f"; reach it with: remux_audio.py {a.render} {mix} --master --target {a.target:g} --tp {a.tp:g} --out {a.out}"))
    print(f"{a.out}: {m.integrated:.1f} LUFS, TP {m.true_peak:.1f} dBTP; {got} frames, video {length:.3f}s audio {sound:.3f}s  "
          + ("OK" if not faults else "FAIL: " + "; ".join(faults)))
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main())
