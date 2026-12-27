#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = ["uppercut-beat-grid[librosa]>=1.3.0"]
# ///
"""Beat grids: detect them, plan them, choose cuts from weighted hits, and check cuts and sounds against the picture.

A command over uppercut-beat-grid that also reads any media ffmpeg can decode (a video's audio included).

Subcommands:
  detect MEDIA [--json beats.json] [--bpm-hint BPM]
      Tempo, beats, a downbeat guess, per-beat energy, onsets and drift. The tempo is a constant period and phase
      fitted to the onsets, so 142.01 reads as 142.01 (not a tracker's binned 143.55). A song with a slowed intro or
      outro, a second beat or a dropped half beat is split there, and each part gets its own grid ("sections").
  grid --bpm 128 --duration 15 [--offset 0.0] [--fps 60] [--json grid.json]
      A planned grid: beat and half-beat times, bar numbers, and each beat's frame index at the given fps.
  align --cuts cuts.json [--beats beats.json] [--hits hits.json] [--tolerance-ms 17] [--half] [--auto-offset]
      For each cut, the distance to the nearest beat (or half-beat with --half). Exit code 1 if any cut misses.
      17 ms is one frame at 60 fps; use 34 ms for 30 fps delivery. Use --auto-offset when measuring someone
      else's delivered file: detected beats lag the true transients by a constant, so judge the residuals.
      Every rate prints beside its chance baseline: what the same cut list scores when slid against the grid.
      --hits adds the share of cuts on a weighted hit (--floor 0.6). A cut list of 5 or more shots whose lengths
      hardly vary (CV under --min-cv, here 0.1) fails: cuts follow hits and vary.
  cuts --hits hits.json [--window A:B] [--shot MIN:TARGET:MAX] [--floor 0.6] [--fps 60] [--json cuts.json]
      A cut list chosen from track_map.py --hits: on the strongest hits, with shot lengths that vary inside the range.
      Give each section its own window and range (a hook 0.4:0.85:1.75, a verse 0.8:1.7:3.45).
  events MEDIA --events events.json [--tolerance 0.034] [--min-rise 6]
      Is there a sound on each picture event? events: [{"t": 25.125, "id": "breach"}, ...], or a mix.py cue list or
      beats.resolved.json (their cues, at their peak). Exit code 1 names each miss and where the nearest sound is.

A grid's tempo can still be read double or half what the music feels like: --bpm-hint settles it.
"""
import os, subprocess, sys, tempfile

from ffpin import FFMPEG
from output_path import output_path

try:
    from uppercut_beat_grid.cli import main as kit
except ImportError:
    from kitshim import rerun
    rerun(__file__, "uppercut-beat-grid[librosa]>=1.3.0")


def media_at(args):
    """The index of the media argument of detect and events (every option of theirs takes a value)."""
    i = 1
    while i < len(args):
        if not args[i].startswith("-"):
            return i
        i += 1 if "=" in args[i] else 2
    return None


def main(args):
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args else 2
    sys.stdout.reconfigure(encoding="utf-8")
    for flag, value in zip(args, args[1:]):
        if flag == "--json":
            output_path(value)
    if args[0] == "detect" and not any(x.startswith("--backend") for x in args):
        args = [*args, "--backend", "librosa-fit"]      # the fit track_map.py uses: it reads a dense full mix
    if args[0] == "align" and not any(x.startswith("--min-cv") for x in args):
        args = [*args, "--min-cv", "0.1"]
    at = media_at(args) if args[0] in ("detect", "events") else None
    if at is None:
        return kit(args)
    with tempfile.TemporaryDirectory() as folder:
        wav = os.path.join(folder, os.path.splitext(os.path.basename(args[at]))[0] + ".wav")
        r = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", args[at], "-vn", "-ac", "1", "-ar", "44100",
                            "-c:a", "pcm_s16le", wav])
        if r.returncode:
            sys.exit(f"{args[at]}: ffmpeg could not read its audio")
        return kit([*args[:at], wav, *args[at + 1:]])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
