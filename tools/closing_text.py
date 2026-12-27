#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = ["uppercut-screen-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-screen-text%401.0.1/uppercut_screen_text-1.0.1-py3-none-any.whl"]
# ///
"""Read the last frame of a video and fail when the words it should end on are not there to read.

Usage:
  closing_text.py VIDEO --text "example.com" [--text "..."] [--json qa/closing.json]
The last frame is decoded from the end of the picture, read by OCR, and each text has to be on it, spelled as asked (one
letter in six may be misread) and standing at least 3:1 off what is behind it, so a card caught halfway through its fade
fails too.
Import:  wanted(brief, cues, duration) -> [(text, who asked for it)]
What a piece should end on comes from two places: the row of EDIT.md's request that says what to end, close or finish on
("End on the site name, example.com"), and the beat sheet's last cue when it is up in the piece's last second.
Why: a finished film faded its site name out 0.5 s before the end and passed every other check.
"""
import argparse, difflib, html, json, os, re, subprocess, sys

import edit_brief
from ffpin import FFMPEG, FFPROBE
from output_path import output_path

ALIKE, CONTRAST, LAST_SECOND = 0.84, 3.0, 1.0
ENDS_ON = re.compile(r"\b(?:end|close|finish|conclude|wrap up|sign off)(?:s|es|ing)?\b(?!-?\s*up)(?:\s+\w+){0,3}?\s+(?:on|with)\b|"
                     r"\b(?:end|closing)\s+(?:card|screen|title|text)\b", re.I)
AT_THE_END = re.compile(r"\b(?:final|last)\s+(?:card|frame|shot|screen|thing)\b|\bat the (?:very )?end\b|\boutro\b", re.I)
SPOKEN = re.compile(r"\b(?:say|says|saying|said|sings?|line)\b", re.I)
QUOTED = re.compile(r"[\"“]([^\"”]{2,80})[\"”]")
ADDRESS = re.compile(r"\S+@[\w-]+\.\w+|(?<!\w)@\w{2,}|\b[\w-]+(?:\.[\w-]+)*\.(?!(?:mp4|mov|png|jpe?g|svg|wav|mp3|md|json|srt)\b)[a-z]{2,6}\b(?:/[\w/-]*)?", re.I)


def asked(brief):
    """(the request ends on something, [the words it gives for it])."""
    ends, texts = False, []
    for row in edit_brief.table(brief, "The request"):
        said = row[1].strip().strip("\"“”").replace("\\|", "|") if len(row) > 1 else ""
        on = ENDS_ON.search(said)
        if not (on or AT_THE_END.search(said)) or SPOKEN.search(said):
            continue
        ends = ends or bool(on)
        texts += QUOTED.findall(said) or ADDRESS.findall(said)
    return ends, list(dict.fromkeys(t.strip(" .,") for t in texts))


def last_cues(cues, duration, ends):
    """The cues that close the piece: the last ones to leave, when they are up in its last second or the request names an ending."""
    drawn = [c for c in cues if c.get("kind") not in ("sfx", "punch-in", "brand-bug", "now-playing") and "end" in c]
    last = max((min(c["end"], duration) for c in drawn), default=0)
    return [c for c in drawn if min(c["end"], duration) >= last - 0.05] if ends or last >= duration - LAST_SECOND else []


def cue_texts(cue):
    """Every string the viewer reads from this cue, one per line of content."""
    ct = cue.get("content") or {}
    lines = [ct.get(k) for k in ("kicker", "number", "title", "subtitle", "body", "artist", "label", "caption")]
    lines += list(ct.get("items") or [])
    if ct.get("html"):
        plain = re.sub(r"<(script|style)\b.*?</\1>", " ", ct["html"], flags=re.S)
        lines += [html.unescape(t) for t in re.split(r"<[^>]+>", plain)]
    return [str(t).strip() for t in lines if str(t or "").strip()]


def wanted(brief, cues, duration):
    ends, texts = asked(brief)
    out = [(t, "the request") for t in texts]
    for cue in last_cues(cues, duration, ends):
        lines = [] if cue.get("flash") else cue_texts(cue)
        out += [(t, cue["id"]) for t in (lines[-1:] if cue.get("kind") == "custom" else lines)]   # a staged scene ends on its last line
    first = {}
    for text, who in out:
        first.setdefault(plain(text), (text, who))
    return [first[key] for key in first if not any(key in other and key != other for other in first)]


def plain(text):
    return re.sub(r"[\W_]+", "", text.lower())


def likeness(want, read):
    """How much of `want` is in what was read, as one run of letters."""
    want, read = plain(want), plain(read)
    if not want or want in read:
        return 1.0
    windows = (read[i:i + len(want) + pad] for pad in (-1, 0, 1) for i in range(max(1, len(read) - len(want) - pad + 1)))
    return max((difflib.SequenceMatcher(None, want, w, autojunk=False).ratio() for w in windows), default=0.0)


def last_frame(path):
    """The last picture the file holds, in grey: its end is decoded, reaching further back when nothing comes out."""
    import numpy as np
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,duration:format=duration",
                          "-of", "json", path], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    data = json.loads(out or "{}")
    if not data.get("streams"):
        sys.exit(f"FAIL {path} has no picture; render it again, then run this check again")
    v = data["streams"][0]
    w, h, seconds = v["width"], v["height"], float(v.get("duration") or data["format"]["duration"])
    for back in (0.5, 5.0, seconds):
        raw = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-ss", f"{max(0.0, seconds - back):.3f}", "-i", path, "-map", "0:v:0",
                              "-vf", "format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
        if len(raw) >= w * h:
            whole = len(raw) // (w * h)
            return np.frombuffer(raw[(whole - 1) * w * h:whole * w * h], np.uint8).reshape(h, w)
    sys.exit(f"FAIL no frame of {path} could be decoded; render it again, then run this check again")


def stands_off(grey, box):
    """The contrast ratio between the ink of a line and what is behind it."""
    import numpy as np
    x0, y0, x1, y1 = (max(0, int(v)) for v in box)
    light = (np.percentile(grey[y0:y1, x0:x1], [4, 96]) / 255) ** 2.2
    return float((light[1] + 0.05) / (light[0] + 0.05))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("--text", action="append", required=True); ap.add_argument("--json", type=output_path)
    a = ap.parse_args()
    from uppercut_screen_text import Reader
    grey = last_frame(a.video)
    lines = [(line, stands_off(grey, line.box)) for line in Reader()(grey)]
    clear = " ".join(line.text for line, ratio in lines if ratio >= CONTRAST)
    everything = " ".join(line.text for line, _ in lines)
    faults = []
    for text in a.text:
        if likeness(text, clear) >= ALIKE:
            continue
        faint = likeness(text, everything) >= ALIKE
        faults.append(f"the last frame of {os.path.basename(a.video)} " + (f"shows \"{text}\" too faint to read, as if it is fading out" if faint else
                      f"does not show \"{text}\"" + (f"; it reads \"{everything[:80]}\"" if everything else "; it has no text")))
    for f in faults:
        print("FAULT", f)
    print(f"{len(a.text) - len(faults)} of {len(a.text)} closing texts can be read on the last frame")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"wanted": a.text, "read": [{"text": line.text, "box": [int(v) for v in line.box], "contrast": round(r, 1)} for line, r in lines],
                       "faults": faults}, f, indent=1, ensure_ascii=False)
    sys.exit(1 if faults else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
