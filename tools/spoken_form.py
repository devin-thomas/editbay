#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-speech-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-speech-text%401.0.0/uppercut_speech_text-1.0.0-py3-none-any.whl"]
# ///
"""Written text to the line a voice should say (the uppercut-speech-text package). The script keeps "$3.2 billion"; the
voice gets the words. Captions and on-screen text use the written line, so a pronunciation fix never reaches the picture.

Numbers, years, decimals, money, percent, units, times, C++, letter acronyms, code in backticks and dashes have rules. A
name is a glossary term with a `spoken` field, which wins: {"canonical": "Kemeny", "spoken": "KEM uh nee", "variants": [],
"why": "name"}. voiceover.py calls this for every sentence and stores both lines in narration.json.

CLI:  spoken_form.py "text" [--glossary glossary.json]
"""
import sys

import uppercut_speech_text
from uppercut_speech_text import spoken  # noqa: F401

if __name__ == "__main__":
    sys.exit(uppercut_speech_text.main(["say", *sys.argv[1:]]))
