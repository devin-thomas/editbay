"""What each shot of a video shows, as text: the lines of LOOK.md, and how they outlive a new render.

LOOK.md holds a block per file: the first 12 characters of the file's sha256, then a line per shot with its time and what the
picture shows. verify_report.py writes the block with the times filled in; the words are written by whoever looked at the sheets.
Every shot that has words is kept in .editbay/shots.json with a print of its picture (its first, middle and last frame on a 24 x
24 grid, in colour). In the next render a shot with the same print and length gets its words back, so only the shots that
changed are looked at again.

Two versions of a shot are the same picture when no cell of the three frames is more than ALIKE away. Encoding the same frames
again at crf 26 instead of 16 moved a cell by 4 at most; a title, a grade or another take moves one by far more. A shot that was
rendered again looks nearly the same: its line opens with "was:" and the words it had, and is open until somebody has looked,
corrected them and taken "was:" off. Of 113 shots of a music video whose every shot was rendered again 68 found such a line, 67 of
them their own.
"""
from __future__ import annotations

import base64
import json
import operator
import os
import re
import zlib

ALIKE = 5     # of 255, the largest step a cell may take between two encodes of one picture
APART = 12    # of 255, the mean step from which two shots look different to a person
WAS = "was:"  # opens a line with the words of an earlier render, for somebody to look and confirm
HEADER = re.compile(r"^[0-9a-f]{12,64}\s*$", re.M)
ROW = re.compile(r"^.{0,12}?\b(\d+):(\d\d(?:\.\d+)?)\b(?:\s*[-\u2013\u2014]\s*(\d+):(\d\d(?:\.\d+)?))?(.*)$")
WORD = re.compile(r"[^\W\d_]{3}")


def clock(t):
    return f"{int(t // 60)}:{t % 60:05.2f}"


def span(shot):
    return f"{clock(shot['start'])}-{clock(shot['end'])}"


def parts(text, digest):
    """(before, the lines of this file's block, after), or None when the text has no block for it."""
    before, name, rest = text.partition(digest[:12])
    if not name:
        return None
    opening, _, rest = rest.partition("\n")
    end = HEADER.search(rest)
    end = end.start() if end else len(rest)
    return before + name + opening + "\n", rest[:end].rstrip().splitlines(), rest[end:]


def row_of(line, shots):
    """(the number of the shot a line is about, its words, whether they are for this shot alone). Without a shot the number is None. A
    time within 0.05 s of a cut means the shot that starts there. A line with another span than the shot's is about another stretch."""
    m = ROW.match(line)
    if not m:
        return None, "", False
    t = int(m[1]) * 60 + float(m[2])
    near = min(range(len(shots)), key=lambda i: abs(shots[i]["start"] - t))
    if abs(shots[near]["start"] - t) > 0.05:
        near = next((i for i, s in enumerate(shots) if s["start"] <= t < s["end"]), None)
    if near is None:
        return None, "", False
    words = m[5].strip(" \t:|-\u2013\u2014")
    whole = not m[3] or max(abs(shots[near]["start"] - t), abs(shots[near]["end"] - int(m[3]) * 60 - float(m[4]))) <= 0.05
    fits = whole and not words.lower().startswith(WAS)
    return near + 1, re.sub(rf"^{WAS}\s*", "", words, flags=re.I) if WORD.search(words.lower().removeprefix(WAS)) else "", fits


def described(text, digest, shots):
    """({shot number: its words}, {shot number: words to look at again}) in this file's block."""
    found, again = {}, {}
    for line in (parts(text, digest) or ("", [], ""))[1]:
        number, words, fits = row_of(line, shots)
        if words:
            place = found if fits else again
            place[number] = f"{place[number]}; {words}" if number in place else words
    return found, {n: words for n, words in again.items() if n not in found}


def with_rows(text, digest, shots, rows):
    """The text with a line for every shot in rows ({number: words, or "" where they are still to be written}). Lines that are
    there stay as they are; one with a time and no words gets its words."""
    before, lines, after = parts(text, digest) or (f"{text.rstrip()}\n\n{digest[:12]}\n".lstrip(), [], "")
    head, held, current = [], {}, None
    for line in lines:
        number, words, fits = row_of(line, shots)
        current = number or current
        if number in rows and not (words and fits):
            continue   # it is written again below
        (held.setdefault(current, []) if current else head).append(line)
    for number, words in rows.items():
        held.setdefault(number, []).append(f"{span(shots[number - 1])} {words}".rstrip())
    body = [*head, *(line for number in sorted(held) for line in held[number])]
    return before + "\n".join(body) + "\n" + (f"\n{after}" if after else "")


def pack(frames):
    """The print of a shot as text, from the raw cells of its three frames."""
    return base64.b64encode(zlib.compress(b"".join(frames), 9)).decode()


def cells(mark):
    return zlib.decompress(base64.b64decode(mark))


def distance(a, b):
    """The mean step between the cells of two prints."""
    return sum(map(abs, map(operator.sub, a, b))) / len(a)


def same_picture(a, b):
    return len(a) == len(b) and all(abs(x - y) <= ALIKE for x, y in zip(a, b))


def pasted(said, marks):
    """The lines that stand at two or more shots with different pictures: [(shot numbers, the line)]. Numbers in it don't count."""
    groups = {}
    for number, words in sorted(said.items()):
        groups.setdefault(" ".join(re.sub(r"[\W\d_]+", " ", words.lower()).split()), []).append(number)
    found = []
    for numbers in groups.values():
        first, *others = (cells(marks[n - 1]) for n in numbers)
        if any(distance(first, other) > APART for other in others):
            found.append((numbers, said[numbers[0]]))
    return found


class Kept:
    """The described shots of every version of a project."""

    def __init__(self, path):
        self.path = path
        try:
            with open(path, encoding="utf-8") as fh:
                self.shots = json.load(fh)["shots"]
        except (OSError, ValueError, KeyError):
            self.shots = []
        self.cells = [cells(s["print"]) for s in self.shots]

    def at(self, mark, seconds):
        """Which kept shot shows this picture for as long, the newest first."""
        mine = cells(mark)
        return next((i for i in reversed(self.as_long(seconds)) if same_picture(self.cells[i], mine)), None)

    def as_long(self, seconds):
        return [i for i, s in enumerate(self.shots) if abs(s["seconds"] - seconds) <= max(0.1, 0.04 * seconds)]

    def words(self, mark, seconds):
        i = self.at(mark, seconds)
        return "" if i is None else self.shots[i]["shows"]

    def nearly(self, mark, seconds):
        """The words of the kept shot that looks most like this one, or "" when none looks like it."""
        mine = cells(mark)
        near = min(((distance(self.cells[i], mine), i) for i in self.as_long(seconds)), default=(APART + 1, 0))
        return self.shots[near[1]]["shows"] if near[0] <= APART else ""

    def keep(self, rows):
        """rows: [(print, seconds, words)]."""
        for mark, seconds, words in rows:
            i = self.at(mark, seconds)
            if i is None:
                self.shots.append({"seconds": round(seconds, 3), "shows": words, "print": mark})
                self.cells.append(cells(mark))
            else:
                self.shots[i]["shows"] = words
        if rows:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            part = f"{self.path}.{os.getpid()}"
            with open(part, "w", encoding="utf-8") as fh:
                json.dump({"shots": self.shots}, fh, ensure_ascii=False, indent=1)
            os.replace(part, self.path)
