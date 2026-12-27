#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-beat-grid>=1.1.0"]
# ///
"""Generate an original music bed at an exact tempo, with the beat grid it was built on.

A command over uppercut-beat-grid's bed synthesis. Because the grid is known, cuts can land on beats with zero
detection error. Deterministic (same arguments, same samples).

Usage:
  beat_bed.py --bpm 124 --sections intro:2,build:4,drop:4,outro:2 --out sound/bed [--style pulse|lofi|drive]
              [--key A --scale minor] [--seed 3] [--fps 60] [--end-hit] [--gaps 24]
Sections: name:bars pairs. Names that shape the arrangement: intro (pad + hat), build (adds kick, rising filter),
groove (kit + bass, no arp: under a voice), drop (full kit + bass + arp), break (pad only), outro (kit falls away),
hold (sustained chord for a lockup). --gaps 24 silences the half beat before beat 24 (a pre-drop gap).
Writes OUT.wav (48 kHz stereo, leave loudness to the mix), OUT.stems/{drums,bass,pad,arp}.wav and OUT.grid.json.
It is a bed, not a song: steady, unobtrusive under a voice, punctuated where the sections change.
"""
import sys

try:
    from uppercut_beat_grid.cli import main as kit
except ImportError:
    from kitshim import rerun
    rerun(__file__, "uppercut-beat-grid>=1.1.0")


if __name__ == "__main__":
    if not sys.argv[1:] or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0 if sys.argv[1:] else 2)
    sys.exit(kit(["bed", *sys.argv[1:]]))
