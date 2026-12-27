#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-av-align>=1.1.0"]
# ///
"""Where speech is, measured on pitch rather than level: the edges cut_plan snaps to and keep_edges measures.

Why: a level threshold counts breaths, lip noise and room tone (-35..-45 dBFS on a studio mic) as speech. A talk cut's
joins were checked at -40 dB and passed; measured on pitch, nine of them held 0.5-2.2 s of breath and dead air, which
the speaker heard as too much space between clips. The measurement is the uppercut-av-align package's Speech; its README
has the rule and every method (first, last, pause_at, runs, fit_words). It runs the ffmpeg that ffpin.py resolves.

Import:  from speech import HOP, SR, Speech, decode
CLI:     speech.py MEDIA            each stretch of speech, in seconds
         speech.py MEDIA A-B ...    every 10 ms of those seconds: V voiced loud, v voiced soft, s unvoiced counted as speech,
                                    b unvoiced not speech (breath, noise), . under -48 dB; the level under it
                                    (0 = -60 dB .. 9 = -15 dB and up); pitch in Hz per 100 ms at the right
"""
import sys

import ffpin  # noqa: F401  (puts the pinned ffmpeg first on PATH, where the package looks for it)
from uppercut_av_align import HOP, SPEECH_RATE as SR, Speech, decode_speech as decode  # noqa: F401


if __name__ == "__main__":
    from uppercut_av_align.cli import speech_main
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(speech_main())
