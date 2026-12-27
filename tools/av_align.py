#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-av-align>=1.0.0"]
# ///
"""Line up a separate microphone recording with a camera file by their sound, and say where one runs out.

Usage:
  av_align.py CAMERA MIC [--json align.json] [--out synced.mov] [--reference-stream 0] [--recording-stream 0]
Two recorders run on two clocks: one take's offset grew from 5.50 to 6.56 s, another stayed within 4 ms. The two are
compared in up to 12 windows from start to end, and the last lines say which it is:
  one offset     every window within half a frame at 60 fps
  steady drift   offset plus parts per million, corrected by --out
  uneven         the clocks jumped: exit 1 with the place to split the mic recording
camera time = mic time * rate + offset. For cut_render.py --streams with the camera as the source, the mic's "offset" is
the negative of this one. NO PICTURE lines name the stretch of mic the camera did not cover, before the edit finds it.
--out keeps the camera's picture untouched (its own timestamps, no re-encode) with the mic under it as its only sound: the
source for transcribing and cutting. Measure every take; no two start together. The measurement is the uppercut-av-align
package's; it runs the ffmpeg that ffpin.py resolves.
"""
import sys

import ffpin  # noqa: F401  (puts the pinned ffmpeg first on PATH, where the package looks for it)
from uppercut_av_align.cli import align_main

if __name__ == "__main__":
    if sys.argv[1:] in ([], ["-h"], ["--help"]):
        print(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(align_main())
