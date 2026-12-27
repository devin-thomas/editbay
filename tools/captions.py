#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-caption-groups[fonts]>=1.1.0"]
# ///
"""Caption lines from word timings: the one grouping that burned captions and subtitle files both use.

The grouping, the numerals and the subtitle writers are the uppercut-caption-groups package; this file is editbay's
command and import for it.

Usage:
  captions.py WORDS.json -o captions.srt [-o captions.vtt] [-o captions.json] [--options beats/captions.json]
              [--max-chars 42] [--max-words 7] [--max-gap 0.6] [--min-hold 1.0] [--numbers numerals|spoken]
              [--font FONT.ttf --px 60 --max-width 680] [--edl cut/edl.json]
--edl: the words are on the source's own clock; place them on the cut with this cut list, so a re-cut moves every
       caption without a second words file that can go stale.
--options, one file per video:
  {"fixes": {"cloud code": "Claude Code"},            words the transcript misheard, by phrase, or as the caption shows them
   "keep": ["Bora Bora"],                             names that stay on one line
   "icons": {"3 h": ["n/3.svg", "n/h.svg"]},          phrases drawn as pictures (game notation, a key, a logo)
   "numbers": "numerals"}                             "3 tools"; "spoken" keeps "three tools"
--numbers writes that choice into the --options file, where the scaffold, the caption check and delivery read it too.
A fix that matches nothing exits 1 with the closest words. A word the recogniser split ("example" + ".com.") is one word.
A name keeps its number, and a line is up at least 1 s: critics failed captions up for under 0.6 s in three videos in a
row, because they followed fast speech.
Import: captions.group(words, max_chars=42, max_words=7, max_gap=0.6, **load_options(path)) -> [{"start", "end", "text", "words"}]
"""
import argparse, functools, json, os, sys

import uppercut_caption_groups as package
from uppercut_caption_groups import direction, join_split_tokens, load_words, numerals, retime, srt, vtt  # noqa: F401

CHOICES = ("numerals", "spoken")


def or_exit(call):
    """The package's function; options it cannot use end the tool with the message."""
    @functools.wraps(call)
    def run(*args, **options):
        try:
            return call(*args, **options)
        except package.OptionsError as error:
            sys.exit(f"captions: {error}")
    return run


group, load_options, normalise = map(or_exit, (package.group, package.load_options, package.normalise))


def set_numbers(path, choice):
    """Write the project's choice into its options file, which every caption tool reads."""
    data = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    if data.get("numbers") != choice:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump({**data, "numbers": choice}, f, ensure_ascii=False, indent=1)


def missing_icons(options, base):
    """Pictures the options name that are not in the project: check before building anything on them."""
    return sorted({p for files in (options.get("icons") or {}).values() for p in files if not os.path.isfile(os.path.join(base, p))})


def main(argv=None):
    """The package's command. --numbers beside --options also writes that choice into the options file."""
    from uppercut_caption_groups import cli
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    ap.add_argument("--options"); ap.add_argument("--numbers", choices=CHOICES)
    a = ap.parse_known_args(argv)[0]
    if a.numbers and a.options:
        set_numbers(a.options, a.numbers)
    return cli.main(argv, prog="captions")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
