#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "uppercut-av-align>=1.0.0", "uppercut-video-checks>=1.0.0", "uppercut-caption-groups>=1.1.0"]
# ///
"""Captions against the voice in the file: does each line arrive with its first word?

Usage:
  caption_sync.py RENDER.mp4 captions.srt [--heard qa/heard.json] [--json out.json]
  caption_sync.py RENDER.mp4 captions.srt --fix captions.fixed.srt       writes the captions with every line moved onto
                                                                         its word, then measures the new file
  caption_sync.py RENDER.mp4 words.json [--max-chars 24] [--options beats/captions.json] --fix words.json
                                                                         burned captions: moves the words, for the next scaffold
  caption_sync.py heard.json words.json --words [--offset 1.0]           every word of a render's transcript against its planned
                                                                         time (--offset: where the voice starts); exit 1 when
                                                                         one in ten is 0.15 s or more away, or a third drifts
Captions: SRT, VTT, or a word array ([{text, start, end}], grouped by captions.py as hf_scaffold burns them: --max-chars is 24 on
a portrait frame, 42 on others). RENDER can be any file with the
delivered audio.

Why not trust the transcript: Whisper stamps the first word after a pause 0.2-0.3 s early, and captions copied from it
arrive before the voice; in long pieces they also drift. So the times come from the sound: a speech onset is the first
pitched frame after at least --pause s without speech (speech.py). A line is matched to the word it opens with in --heard
(a transcript of the render), and that word to the onset next to it. A line that starts in the middle of a phrase has no
onset; its word's own time is used, with a wider window because that time is a transcript's. Without --heard, lines are
matched to onsets by time alone.

A line may start from --early s (0.05) before its onset to --late s (0.15) after it; mid-phrase lines get 0.15 s more either
way. Exit 1 when a line is outside, or when the median of the first, middle or last third is (drift). The three medians
are printed on every run.
"""
import argparse, json, os, re, sys

import uppercut_video_checks as vc

import captions as cap
from speech import HOP, Speech
from output_path import output_path

STAMP = re.compile(r"(?:(\d+):)?(\d+):(\d+)[,.](\d+)")


def seconds(text):
    h, m, s, frac = STAMP.search(text).groups()
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + float(f"0.{frac}")


def stamp(t, sep):
    ms = round(max(t, 0) * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def read_words(path):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    if isinstance(d, dict):
        return [(w[0], w[1], w[2].strip()) for s in d["segments"] for w in s.get("words") or []]
    return [(w["start"], w["end"], w["text"].strip()) for w in d]


def read_captions(path, max_chars=42, options=None):
    """[(start, end, text)] of an SRT, a VTT, or a word array."""
    if path.lower().endswith(".json"):
        return [(g["start"], g["end"], g["text"]) for g in cap.group(cap.load_words(path), max_chars, **cap.load_options(options))]
    with open(path, encoding="utf-8-sig") as fh:
        blocks = re.split(r"\n\s*\n", fh.read().replace("\r\n", "\n"))
    out = []
    for block in blocks:
        rows = block.strip().split("\n")
        at = next((i for i, r in enumerate(rows) if "-->" in r), None)
        if at is not None:
            a, b = rows[at].split("-->")
            out.append((seconds(a), seconds(b), " ".join(rows[at + 1:]).strip()))
    return out


def write_captions(path, lines):
    vtt = path.lower().endswith(".vtt")
    sep = "." if vtt else ","
    body = "\n".join(f"{i}\n{stamp(a, sep)} --> {stamp(b, sep)}\n{t}\n" for i, (a, b, t) in enumerate(lines, 1))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(("WEBVTT\n\n" if vtt else "") + body)


def write_words(path, words, lines, moved):
    """The word array with every word shifted by as much as the caption it belongs to."""
    out = []
    for start, end, text in words:
        k = max((i for i, line in enumerate(lines) if line[0] <= start + 1e-3), default=0)
        by = moved[k][0] - lines[k][0]
        out.append({"text": text, "start": round(start + by, 3), "end": round(end + by, 3)})
    for one, two in zip(out, out[1:]):
        one["end"] = max(one["start"], min(one["end"], two["start"]))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("captions"); ap.add_argument("--heard"); ap.add_argument("--fix", type=output_path, metavar="OUT")
    ap.add_argument("--early", type=float, default=0.05); ap.add_argument("--late", type=float, default=0.15)
    ap.add_argument("--pause", type=float, default=0.15); ap.add_argument("--json", type=output_path)
    ap.add_argument("--words", action="store_true"); ap.add_argument("--offset", type=float, default=0.0)
    ap.add_argument("--max-chars", type=int, default=42); ap.add_argument("--options", help="captions.py --options file: fixes, keep, icons")
    a = ap.parse_args()
    if a.words:
        planned = [(s + a.offset, e + a.offset, t) for s, e, t in read_words(a.captions)]
        offsets = vc.word_offsets(planned, read_words(a.video))
        faults = vc.word_time_faults(offsets)
        for f in faults:
            print(f"FAULT word-times {f.time:.2f}s {f.text}")
        print(f"{len(offsets)} of {len(planned)} words measured")
        if a.json:
            with open(a.json, "w", encoding="utf-8") as fh:
                json.dump({"words": len(offsets), "faults": [{"t": f.time, "text": f.text} for f in faults]}, fh, indent=1)
        sys.exit(1 if faults else 0)
    lines = read_captions(a.captions, a.max_chars, a.options)
    onsets = vc.speech_onsets(Speech.load(a.video).speech, HOP, pause=a.pause)
    heard = read_words(a.heard) if a.heard else []
    window = {"early": a.early, "late": a.late}
    timings = vc.caption_timing(lines, onsets, heard)
    if a.fix:
        moved = vc.retime(lines, timings, **window)
        if a.fix.lower().endswith(".json"):
            write_words(a.fix, read_words(a.captions), lines, moved)
            lines = read_captions(a.fix, a.max_chars, a.options)
        else:
            lines = moved
            write_captions(a.fix, lines)
        print(f"wrote {a.fix}")
        timings = vc.caption_timing(lines, onsets, heard)
    faults, thirds = vc.caption_faults(lines, timings, **window), vc.drift(timings)
    for f in faults:
        print(f"FAULT captions   {f.time:.2f}s {f.text}")
    print(f"{len(timings)} of {len(lines)} lines measured; median offset by thirds " +
          (" / ".join(f"{m:+.2f}s" for m in thirds) or "-"))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"captions": os.path.abspath(a.captions), "thirds": thirds,
                       "lines": [{**t._asdict(), "offset": round(t.offset, 3)} for t in timings],
                       "faults": [{"t": f.time, "text": f.text} for f in faults]}, fh, indent=1)
    sys.exit(1 if faults else 0)


if __name__ == "__main__":
    main()
