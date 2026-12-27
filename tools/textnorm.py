#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-speech-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-speech-text%401.0.0/uppercut_speech_text-1.0.0-py3-none-any.whl"]
# ///
"""Do two texts say the same thing? The one normaliser for a script and what a recogniser heard: the uppercut-speech-text
package, under the names editbay's tools import.

  normalise(text) -> [word, ...]
  differences(expected, heard, glossary=None) -> [{"kind": "real" | "spelling", "expected", "heard", "at"}]
  load_glossary(path) -> {"terms": [{"canonical", "variants", "why", "spoken"?}]}, or stops with the incomplete term
CLI:  textnorm.py "expected text" "heard text" [--glossary glossary.json]     exit 1 on a real difference
"""
import sys

import uppercut_speech_text
from uppercut_speech_text import differences, normalise  # noqa: F401


def load_glossary(path):
    try:
        return uppercut_speech_text.load_glossary(path)
    except uppercut_speech_text.GlossaryError as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    sys.exit(uppercut_speech_text.main(["compare", *sys.argv[1:]]))
