#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Write an edit brief from the creator's own sentences, and check that each one ends as a finished file.

Usage:
  edit_brief.py start EDIT.md [--request request.md] [--title T] [--watched-on phone,desktop] [--frame 1080x1080]
                [--picture rendered] [--ceiling 25:00] [--first-draft +60|17:30] [--deliver-by +240|21:00]
      Reads request.md (the creator's messages, verbatim; add each new message to it) and writes EDIT.md with one row
      per sentence. On an existing EDIT.md it adds a row for every new sentence and keeps everything else.
      --watched-on sets the frame: phone 1080x1920, desktop or tv 1920x1080, feed 1080x1350. Times are minutes from
      now (+60) or a clock time. --picture rendered: every picture comes out of a game engine or a 3D renderer; without
      it a screen, an app or a camera is in it. Lessons saved by earlier videos (LESSONS.md beside your config) are printed with it.
  edit_brief.py check EDIT.md [--request request.md] [--finished]
      Exits 1 and prints each fault with its fix: a sentence with no row, a row that names no file, a first deliverable
      that is not first in the build order, an empty field, fewer than three hooks, a frame that does not suit the
      viewing device, an input with no stand-in, a missing clock time. Reads outline.md beside it when there is one.
      --finished: every file the rows name is on disk with content.
  edit_brief.py handoff EDIT.md
      For a run on another machine or agent: writes handoff.json with the SHA-256 and size of every file named under
      Sources and "Needs from the creator", plus the commit for text files. Exits 1 with the command that fixes it
      while a file is absent or a text file is uncommitted.

Why: one run planned the platform the creator named first as later work, and he found out hours afterwards, when a
master for another platform already existed. The rows quote him, so the plan can be compared with the request.
"""
import argparse, datetime as dt, hashlib, json, os, re, subprocess, sys
from pathlib import Path

PICTURES = ("captured", "rendered")
FRAMES = {"phone": "1080x1920", "desktop": "1920x1080", "tv": "1920x1080", "feed": "1080x1350"}
MEDIA = {".mp4", ".mov", ".webm", ".mkv", ".gif", ".png", ".jpg", ".jpeg", ".wav", ".mp3", ".flac", ".m4a"}
PICTURE = {".mp4", ".mov", ".webm", ".mkv", ".gif"}
FILE = re.compile(r"[\w./\\~:+-]*[\w-]\.[A-Za-z]\w{1,5}(?![\w/])")
FIELDS = ["Goal", "Audience", "Why it matters to them", "Watched on", "Frame", "Length", "First draft by", "Delivery by"]

TEMPLATE = """# EDIT: {title}

## The request

Every sentence of `request.md` in the creator's words, the file that delivers it (add `@ 0:12-0:18` for a shot), and
its place in the build. A sentence about the audience or the feeling points at the file that shows it.

| # | The creator's words | Delivered by | Build order |
|---|---|---|---|
{rows}

## The piece

- Goal:
- Audience:
- Why it matters to them:
- Watched on: {watched}
- Frame: {frame}
- Picture: {picture}
- Delivery profile:
- Length: natural, up to {ceiling}
- Brand:
- Style:
- Reference:
- Voice:
- Proof on screen:
- Host has made or used:
- Sources:

## Hooks

1. 
2. 
3. 

## Needs from the creator

| Input | Stand-in in the build now | Where the real one goes |
|---|---|---|

## Route and machines

## Times and proof

- First draft by: {draft}
- Delivery by: {deliver}
- Render budget: 3
- Finished when: `edit_brief.py check EDIT.md --finished` prints PASS

## Rounds
"""


def sentences(text):
    out = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*>#]+|\d+[.)])\s+", "", line).strip()
        if line and not re.fullmatch(r"[-=*_ ]+", line):
            line = re.sub(r"\b(e\.g|i\.e|vs|etc|mr|mrs|dr|no)\. ", lambda m: m.group(0)[:-1] + "\0", line, flags=re.I)
            out += [s.replace("\0", " ").strip() for s in re.split(r"(?<=[.!?])[\"'”’)]*\s+(?=\S)", line) if s.strip()]
    return out


def key(text):
    return re.sub(r"\W+", " ", text.replace("\\|", "|")).strip().lower()


def table(text, heading):
    """Rows (lists of cells) of the first table under `## heading`."""
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    rows = [[c.strip() for c in re.split(r"(?<!\\)\|", l.strip())[1:-1]] for l in (m.group(1).splitlines() if m else [])
            if l.strip().startswith("|")]
    return rows[2:]


def field(text, name):
    m = re.search(rf"^- {re.escape(name)}:[ \t]*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def files_in(cell):
    return [f.replace("\\", "/") for f in FILE.findall(cell)]


def clock(value, now):
    if value.startswith("+"):
        t = now + dt.timedelta(minutes=float(value[1:]))
    else:
        h, m = map(int, value.split(":"))
        t = now.replace(hour=h, minute=m)
        if t < now:
            t += dt.timedelta(days=1)
    return t.strftime("%Y-%m-%d ") + t.strftime("%I:%M %p").lstrip("0")


def frame_for(watched):
    try:
        return ", ".join(dict.fromkeys(FRAMES[w.strip()] for w in watched.lower().split(",")))
    except KeyError as e:
        sys.exit(f"--watched-on {e.args[0]}: use {', '.join(FRAMES)}, or a comma-separated list of them")


def start(a):
    request, brief = Path(a.request or a.brief.parent / "request.md"), a.brief
    if not request.exists():
        sys.exit(f"{request}: save the creator's messages there word for word, then run this again")
    said = sentences(request.read_text(encoding="utf-8"))
    row = lambda n, s: f'| {n} | "{s.replace("|", chr(92) + "|")}" |  |  |'
    if brief.exists():
        text = brief.read_text(encoding="utf-8")
        have = table(text, "The request")
        quoted = {key(r[1]) for r in have if len(r) > 1}
        fresh = [s for s in said if key(s) not in quoted]
        if fresh:
            lines = text.splitlines()
            at = next((i for i, l in enumerate(lines) if l.strip() == "## The request"), None)
            if at is None:
                sys.exit(f'{brief}: add a "## The request" heading with the table header, then run this again')
            while not lines[at].startswith("|"):
                at += 1
            while at < len(lines) and lines[at].startswith("|"):
                at += 1
            n = max([int(r[0]) for r in have if r[0].isdigit()] or [0])
            lines[at:at] = [row(n + i, s) for i, s in enumerate(fresh, 1)]
            brief.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{brief}: {len(fresh)} sentence(s) added, {len(quoted)} kept")
        return
    now = dt.datetime.now()
    frame = f"{a.frame}, the creator's choice" if a.frame else frame_for(a.watched_on)
    ceiling = a.ceiling or ("3:00" if a.watched_on == "phone" else "25:00")
    brief.write_text(TEMPLATE.format(picture=a.picture, title=a.title or brief.resolve().parent.name, watched=a.watched_on, frame=frame,
                                     rows="\n".join(row(i, s) for i, s in enumerate(said, 1)), ceiling=ceiling,
                                     draft=clock(a.first_draft, now), deliver=clock(a.deliver_by, now)), encoding="utf-8")
    print(f"{brief}: {len(said)} sentences, frame {frame}, first draft by {clock(a.first_draft, now)}")
    lessons = Path(os.environ.get("EDITBAY_CONFIG") or "~/.config/editbay/config.json").expanduser().parent / "LESSONS.md"
    if lessons.is_file():
        print(f"lessons from earlier videos ({lessons}); apply each one that fits this piece:")
        print("\n".join("  " + line for line in lessons.read_text(encoding="utf-8").splitlines() if line.startswith("- ")))


def extra_sections(text, name, template):
    """The brief has one shape, so everything in the plan sits in a row with a file, or in a field of the piece."""
    known = {m.lower() for m in re.findall(r"^(?:## |- )([^:\n]+)", template, re.M)}
    for title in re.findall(r"^(?:## |- (?=[^:\n|]{3,40}:))([^:\n]+)", text.split("## Rounds")[0], re.M):
        if title.strip().lower() not in known:
            yield (f'{name}: move "{title.strip()}" into "The request": quote the sentence it came from, name the file that '
                   f"delivers it, and give it a build order")


def check(a):
    text = a.brief.read_text(encoding="utf-8")
    base, faults = a.brief.resolve().parent, []
    request = Path(a.request or base / "request.md")
    rows = table(text, "The request")
    quoted = {key(r[1]) for r in rows if len(r) > 1}
    if request.exists():
        for s in sentences(request.read_text(encoding="utf-8")):
            if key(s) not in quoted:
                faults.append(f'no row for "{s}": run `edit_brief.py start {a.brief}` to add it')
    else:
        faults.append(f"{request}: save the creator's messages there word for word")
    film = []
    for r in rows:
        r += [""] * (4 - len(r))
        found = files_in(r[2])
        if not found:
            faults.append(f'row {r[0]} ({r[1][:60]}) says "{r[2]}": name the file that delivers it')
        if not re.fullmatch(r"\d+", r[3]):
            faults.append(f"row {r[0]}: build order is \"{r[3]}\"; write its number in the build")
        elif any(Path(f).suffix.lower() in PICTURE for f in found):
            film.append((int(r[3]), r[0], found[0]))
        if a.finished:
            faults += [f"row {r[0]}: {f} is not finished; build it, then run this again" for f in found
                       if not ((base / f).is_file() and (base / f).stat().st_size)]
    if film and film[0][0] > min(o for o, _, _ in film):
        faults.append(f"{film[0][2]} (row {film[0][1]}) is the first deliverable the creator names and has build order "
                      f"{film[0][0]}: build it first")
    faults += [f'"{f}:" is empty: write it from the request and the footage' for f in FIELDS if not field(text, f)]
    hooks = re.search(r"^## Hooks\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    n = len(re.findall(r"^\d+\.[ \t]+\S", hooks.group(1), re.M)) if hooks else 0
    if n < 3:
        faults.append(f"{n} hooks: write three candidates (a claim, a number, a before and after, the viewer's question)")
    if field(text, "Picture") not in ("", *PICTURES):
        faults.append(f'"Picture: {field(text, "Picture")}": write {" or ".join(PICTURES)}')
    watched, frame = field(text, "Watched on"), field(text, "Frame")
    if "creator" not in frame:
        for w in filter(None, (w.strip().lower() for w in watched.split(","))):
            if w not in FRAMES:
                faults.append(f'watched on "{w}": use {", ".join(FRAMES)}')
            elif FRAMES[w] not in frame:
                faults.append(f"watched on {w}, frame {frame}: add {FRAMES[w]}")
    for f in ("First draft by", "Delivery by"):
        if field(text, f) and not re.search(r"\d{1,2}:\d\d", field(text, f)):
            faults.append(f'"{f}: {field(text, f)}": give a clock time')
    for r in table(text, "Needs from the creator"):
        if len(r) < 3 or not r[1]:
            faults.append(f"{r[0]} has no stand-in: make a working one now, so the build runs while the real one is on its way")
    faults += extra_sections(text, a.brief.name, TEMPLATE)
    outline = base / "outline.md"
    if outline.exists():
        faults += check_outline(outline.read_text(encoding="utf-8"), field(text, "Host has made or used"))
    for f in faults:
        print("FIX", f)
    print(f"{len(faults)} to fix in {a.brief}" if faults else f"PASS: {len(rows)} sentences, "
          + ("every file on disk" if a.finished else "each with a file and a place in the build"))
    sys.exit(1 if faults else 0)


def check_outline(text, host):
    for want in ("Hook", "Why it matters", "Key points"):
        if not re.search(rf"^## {want}.*\n+(?:.*\n)*?[-|]\s*\S", text, re.M):
            yield f'outline.md needs a "{want}" section with something in it'
    made = [h.strip().lower() for h in host.split(";") if h.strip()]
    for r in table(text, "Key points"):
        own = r[1].lower() if len(r) > 1 else ""
        if not any(m in own or (own and own in m) for m in made):
            yield (f'outline point "{r[0]}" rests on "{r[1] if len(r) > 1 else ""}", which is not under "Host has made or '
                   f'used" ({host or "empty"}): tie it to something the host has done, or show it with a card or a capture')


def handoff(a):
    text, base = a.brief.read_text(encoding="utf-8"), a.brief.resolve().parent
    wanted = files_in(field(text, "Sources")) + [f for r in table(text, "Needs from the creator") for f in files_in(r[1])]
    git = lambda *args: subprocess.run(["git", "-C", str(base), *args], capture_output=True, text=True, encoding="utf-8")
    files, faults = [], []
    for f in dict.fromkeys([a.brief.name, "request.md", *wanted]):
        p = base / f
        if not p.is_file():
            faults.append(f"{f} is not in {base}: copy it there, or correct its path under Sources")
            continue
        entry = {"path": f, "bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        if p.suffix.lower() not in MEDIA:
            entry["commit"] = git("log", "-1", "--format=%H", "--", f).stdout.strip()
            if not entry["commit"] or git("status", "--porcelain", "--", f).stdout.strip():
                faults.append(f'{f} is uncommitted: git add {f} && git commit -m "Pin {f}"')
        files.append(entry)
    for f in faults:
        print("FIX", f)
    if faults:
        sys.exit(1)
    out = base / "handoff.json"
    out.write_text(json.dumps({"commit": git("rev-parse", "HEAD").stdout.strip(), "files": files}, indent=1), encoding="utf-8")
    print(f"PASS: {len(files)} inputs pinned in {out}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s, c, h = sub.add_parser("start"), sub.add_parser("check"), sub.add_parser("handoff")
    for p in (s, c, h):
        p.add_argument("brief", type=Path)
    for p in (s, c):
        p.add_argument("--request")
    s.add_argument("--title"); s.add_argument("--watched-on", default="desktop"); s.add_argument("--frame")
    s.add_argument("--picture", choices=PICTURES, default="captured"); s.add_argument("--ceiling"); s.add_argument("--first-draft", default="+60"); s.add_argument("--deliver-by", default="+240")
    c.add_argument("--finished", action="store_true")
    a = ap.parse_args()
    {"start": start, "check": check, "handoff": handoff}[a.cmd](a)


if __name__ == "__main__":
    main()
