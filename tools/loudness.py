#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-ffmpeg-loudness>=1.1.0"]
# ///
"""Measure (and optionally normalise) loudness the way platforms do: EBU R128 integrated LUFS, LRA, true peak.

A command over uppercut-ffmpeg-loudness, run with the pinned ffmpeg.

Usage:
  loudness.py FILE [FILE ...] [--target -14] [--tp -1.0] [--json OUT]   measure; exit 1 if outside target ±1 LU or TP over
  loudness.py FILE --normalize OUT --target -16 --tp -1.5 [--linear-only]
                              one gain when it lands within 0.5 LU under the ceiling, else two-pass dynamic loudnorm.
                              The line and the JSON name the mode. Audio is trimmed to the picture's length.
                              --linear-only never compresses (a supplied song keeps its dynamics).
Targets (house defaults): -14 LUFS for reels/shorts/music-led pieces, -16 LUFS for narrated explainers;
true peak <= -1 dBTP measured on the DELIVERED file (AAC transcodes add ~0.3 dB: leave headroom, re-measure).
"""
import argparse, json, math, sys

from ffpin import FFMPEG  # noqa: F401  (importing it puts the pinned ffmpeg first on PATH, where the kit looks)
from output_path import output_path

try:
    from uppercut_ffmpeg_loudness import LoudnessError, measure, normalize
except ImportError:
    from kitshim import rerun
    rerun(__file__, "uppercut-ffmpeg-loudness>=1.1.0")


def record(path, m, **extra):
    finite = lambda v: v if v is not None and math.isfinite(v) else None
    return {"file": path, "integrated_lufs": finite(m.integrated), "lra": finite(m.lra),
            "true_peak_dbtp": finite(m.true_peak), **extra}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+"); ap.add_argument("--target", type=float); ap.add_argument("--tp", type=float, default=-1.0)
    ap.add_argument("--normalize", type=output_path, metavar="OUT"); ap.add_argument("--json", type=output_path); ap.add_argument("--linear-only", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if a.normalize:
            if a.target is None:
                sys.exit("--normalize needs --target")
            how = dict(mode="gain", headroom_db=0.0, max_gain_db=None) if a.linear_only else dict(mode="auto")
            r = normalize(a.files[0], a.normalize, a.target, a.tp, bitrate=320_000, trim_to_video=True, **how)
            mode = "linear" if r.mode == "gain" else r.mode
            res = [record(a.normalize, r.after, mode=mode)]
        else:
            res = [record(f, measure(f)) for f in a.files]
    except LoudnessError as e:
        sys.exit(f"loudness: {e}")
    bad = 0
    for r in res:
        verdict = ""
        if a.target is not None:
            lufs, peak = r["integrated_lufs"], r["true_peak_dbtp"]
            ok = lufs is not None and abs(lufs - a.target) <= 1.0 and not (peak is not None and peak > a.tp)
            bad += not ok
            verdict = f"  {'OK' if ok else 'FAIL'} (target {a.target} ±1 LU, TP <= {a.tp})"
        print(f"{r['file']}: {r['integrated_lufs']} LUFS, LRA {r['lra']} LU, TP {r['true_peak_dbtp']} dBTP"
              + (f", {r['mode']} mode" if "mode" in r else "") + verdict)
    if a.json:
        json.dump(res, open(a.json, "w", encoding="utf-8"), indent=1)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
