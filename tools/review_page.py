#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["uppercut-revisioned-file>=1.0.0"]
# ///
"""Put a delivery on a phone review page, built and served by @uppercut-labs/review-page (needs Node and npx).

Usage:
  review_page.py build deliver/ [--out review/] [--title "..."] [--project .] [--phone-mb 200]
                                [--now "I'm rendering the vertical cut." [--progress 0.4]]
  review_page.py serve review/ [--port 8765] [--base /name] [--allow-host NAME]
  review_page.py notes review/        read what was sent into notes.json and captions.json (serve does this itself)
  review_page.py check review/        every file listed, every media URL answers a range request with 206

build reads <folder>/manifest.json (from deliver.py or thumbnail.py render), prepares the media and writes the page's
manifest: one item per deliverable with its title and no verdict asked. A new round adds a changed file as the next
version of the same item, so the old and new cut play side by side; earlier versions stay in review/media. A video a
phone cannot play, or one over --phone-mb, gets an H.264 preview labelled "preview, not the master" with the full file
as a download; an MP4 with its index at the end is rewritten with it at the front. The delivered captions are each
video's transcript, and its frame rate is read from the file. --now makes a live page with a progress note.
Questions on the page, with nothing picked or filled in:
  captions  from <folder>/*.srt: which should not appear, and per caption new words (empty keeps what was heard)
  cuts      from <project>/cut/edl.json: which removals to put back, with their words and times
  picks     for a set of titled thumbnails: which to test
Comments on a moment or a spot, with drawings, come back through `review-page comments --format json --stills`.
review/notes.json gets one entry per comment: {id, round, target, version, time, frame, words, said, still,
state: open|done, evidence}. Before the next build, set a handled note's state to done with its evidence (it becomes a
"done" reply on the page, at "reply_at" when set), or give an open one a "question" (it becomes a question reply).
Edited captions go to review/captions.json, which deliver.py picks up.
A video is on the page as finished when editbay has a passed check of its exact bytes (tools/records.py). Any other is titled
"Draft" with what is open, so a first look can go out early and nobody takes it for the finished one.
The server binds to loopback. To read the page on a phone, put your private network's HTTPS proxy in front of the port
and pass its host name to --allow-host.
The package: EDITBAY_REVIEW_PAGE_PACKAGE (a version or a packed .tgz), else 1.5.0 when npm has it, else 1.3.0.
Everything above is 1.5.0. With 1.3.0 the page has the newest cut only (the one before it as a second item), a note box
per file where a leading 0:12 is the time, and the same questions; no drawings, versions or replies. for_1_3 and the
1.3.0 branch of sync go when 1.5.0 is on npm.
"""
import argparse, hashlib, json, os, re, shutil, signal, socket, struct, subprocess, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from uppercut_revisioned_file import write_json

import records

from ffpin import FFMPEG
from share import MB, VIDEO, encode_capped, place, probe, sha256
from output_path import output_path

VERSION = "1.5.0"
FALLBACK = "1.3.0"  # on npm today; delete with for_1_3 when VERSION is
INSTALL = (f"review_page: npm has no {{}}. In a js-kit checkout that holds review-page {VERSION}, run\n"
           f"  npm install && npm run build && npm pack -w @uppercut-labs/review-page\n"
           f"and set EDITBAY_REVIEW_PAGE_PACKAGE to the uppercut-labs-review-page-{VERSION}.tgz it writes.")
STATE = ".rows.json"  # the server does not serve dot files
IMAGES = (".jpg", ".jpeg", ".png", ".webp", ".gif")
AUDIO = (".mp3", ".wav", ".m4a", ".aac", ".flac")


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


@lru_cache(maxsize=None)
def npm_package():
    """VERSION when npm has it, else FALLBACK. Asked once a run."""
    name = "@uppercut-labs/review-page"
    r = subprocess.run([shutil.which("npm") or "npm", "view", f"{name}@{VERSION}", "version"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return f"{name}@{VERSION if r.stdout.strip() == VERSION else FALLBACK}"


def package(built=None):
    """What the environment names, else what this page was built with, else what npm has."""
    return os.environ.get("EDITBAY_REVIEW_PAGE_PACKAGE") or built or npm_package()


def is_old(spec):
    m = re.search(r"(\d+)\.(\d+)\.\d+(?:\.tgz)?$", spec)
    return bool(m) and (int(m[1]), int(m[2])) < (1, 5)


def kit(*args, built=None):
    spec = package(built)
    spec = os.path.abspath(spec) if os.path.isfile(spec) else spec
    return [shutil.which("npx") or "npx", "--yes", f"--package={spec}", "review-page", *map(str, args)]


def run_kit(*args, built=None):
    r = subprocess.run(kit(*args, built=built), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        if re.search(r"E404|ETARGET|notarget|No matching version", r.stderr):
            raise SystemExit(INSTALL.format(package(built)))
        raise SystemExit(f"review_page: review-page {args[0]} failed:\n{(r.stderr or r.stdout).strip()[-1500:]}")
    return r.stdout


def clock(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


def size_of(path):
    bytes_ = path.stat().st_size
    return f"{bytes_ / MB:.1f} MB" if bytes_ >= MB / 10 else f"{max(bytes_ // 1000, 1)} KB"


def slug(text, lower=False):
    out = re.sub(r"[^A-Za-z0-9]+", "-", text.lower() if lower else text).strip("-")
    return out[:80] or "review"


# ---------- media a phone can play ----------

def index_first(path):
    """True when an MP4's moov box comes before its media, so a phone can start and seek without the whole file."""
    with open(path, "rb") as f:
        while True:
            head = f.read(8)
            if len(head) < 8:
                return False
            size, kind = struct.unpack(">I4s", head)
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            used = 8
            if size == 1:
                size, used = struct.unpack(">Q", f.read(8))[0], 16
            if size < used:
                return False
            f.seek(size - used, 1)


def phone_plays(path, info):
    video = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    audio = next((s for s in info["streams"] if s["codec_type"] == "audio"), {})
    picture = (video.get("codec_name") == "h264" and video.get("pix_fmt") in ("yuv420p", "yuvj420p")) or (
        video.get("codec_name") == "hevc" and video.get("codec_tag_string") == "hvc1")
    return path.suffix.lower() in (".mp4", ".mov", ".m4v") and picture and audio.get("codec_name") in (None, "aac", "mp3")


def unlink(path):
    if os.path.lexists(path):
        os.remove(path)


def link(src, dst):
    """A second name for the same bytes, or a copy across drives. The source is never written."""
    unlink(dst)
    try:
        os.link(os.path.realpath(src), dst)
    except OSError:
        place(src, dst)


def copy(src, dst):
    unlink(dst)
    shutil.copy2(src, dst)


def video_entry(src, media, stem, cap_mb):
    """(shown file, is it a preview, facts) for one video."""
    info = probe(src)
    seconds = float(info["format"]["duration"])
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    facts = [f"{int(seconds // 60)}:{int(seconds % 60):02d}", f"{v.get('width')}x{v.get('height')}"]
    shown = media / f"{stem}.mp4"
    unlink(shown)  # an earlier build may have left a second name for the master here; never encode into it
    if src.stat().st_size > cap_mb * MB:
        encode_capped(str(src), str(shown), int(cap_mb * MB))
        return shown, True, facts
    if not phone_plays(src, info):
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(src), "-vf",
                        "scale='trunc(iw*min(1,1920/max(iw,ih))/2)*2':-2", "-c:v", "libx264", "-crf", "21", "-pix_fmt",
                        "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(shown)], check=True)
        return shown, True, facts
    shown = media / f"{stem}{src.suffix.lower()}"
    unlink(shown)
    if index_first(src):
        copy(src, shown)
    else:
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(src), "-map", "0", "-c", "copy",
                        "-movflags", "+faststart", str(shown)], check=True)
    return shown, False, facts


def poster(video, dst):
    """A frame from a tenth of the way in; a phone shows a black box without one."""
    unlink(dst)
    at = float(probe(video)["format"]["duration"]) * 0.1
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-ss", f"{at:.3f}", "-i", str(video), "-frames:v", "1",
                    "-vf", "scale='min(960,iw)':-2", "-q:v", "4", str(dst)], check=True)


# ---------- rows ----------

def seconds_of(stamp):
    h, m, s = stamp.replace(",", ".").split(":")
    return round(int(h) * 3600 + int(m) * 60 + float(s), 3)


def caption_rows(folder, saved):
    """The delivered captions, on the finished timeline, with what was saved on an earlier round."""
    srt = next(iter(sorted(folder.glob("*.srt"))), None)
    if not srt:
        return []
    saved = {r["id"]: r for r in saved}
    rows = []
    for block in re.split(r"\n\s*\n", srt.read_text(encoding="utf-8-sig").strip()):
        lines = block.splitlines()
        stamp = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if stamp is None:
            continue
        start, end = (seconds_of(x.strip()) for x in lines[stamp].split("-->"))
        text = " ".join(lines[stamp + 1:]).strip()
        key = f"cap-{int(round(start * 1000))}"
        rows.append(saved.pop(key, None) or {"id": key, "start": start, "end": end, "heard": text, "corrected": text,
                                             "on_screen": text, "notes": ""})
    return sorted([*rows, *saved.values()], key=lambda r: r["start"])


def cut_rows(edl_path):
    """Each removal with the time, on the finished cut, where its two sides now meet."""
    edl = read_json(edl_path, None)
    if not edl:
        return []
    ends, clock_s = [], 0.0
    for k in edl.get("keep", []):
        if "gap" in k:
            clock_s += k["gap"]
            continue
        clock_s += k["out"] - k["in"]
        ends.append((k["out"], round(clock_s, 3)))
    rows, keys = [], set()
    for n, r in enumerate(edl.get("remove", []), 1):
        before = [e for e in ends if e[0] <= r["in"] + 0.05]
        key = f"cut-{int(round(r['in'] * 1000))}"
        key = f"{key}-{n}" if key in keys else key  # a dropped take starts where the pause before it does
        keys.add(key)
        rows.append({"id": f"cut:{n}", "key": key,
                     "join": max(before)[1] if before else 0.0, "source_in": r["in"],
                     "source_out": r["out"], "reason": r.get("reason", ""), "words": r.get("text", "")})
    return rows


def questions_for(captions, cuts, picks):
    out = []
    if picks:
        out.append({"id": "picks", "type": "multi", "prompt": "Which of these should I test?", "allowOther": False,
                    "options": [{"value": key, "label": title} for key, title in picks]})
    if cuts:
        out.append({"id": "cuts", "type": "multi", "allowOther": False,
                    "prompt": "Which removals should I put back? Times are on the finished cut.",
                    "options": [{"value": c["key"], "label": f"{clock(c['join'])}  {c['words'] or '(silence)'}",
                                 "detail": f"{c['source_out'] - c['source_in']:.1f} s removed ({c['reason']}) at "
                                           f"{clock(c['source_in'])} of the source"} for c in cuts]})
    if captions:
        out.append({"id": "captions-hide", "type": "multi", "allowOther": False,
                    "prompt": "Which captions should not appear on screen?",
                    "options": [{"value": c["id"], "label": f"{clock(c['start'])}  {c['corrected'] or c['heard']}"}
                                for c in captions]})
    for c in captions:
        at, heard = clock(c["start"]), c["heard"] or "(nothing)"
        out.append({"id": f"{c['id']}-said", "type": "text",
                    "prompt": f"{at}  I heard \"{heard}\". What was said? Leave empty if that is right."})
        out.append({"id": f"{c['id']}-shown", "type": "text", "allowComment": True,
                    "prompt": f"{at}  Words to show, if not all of what was said. Leave empty to show it all."})
    return out


# ---------- what was sent ----------

def sync(folder):
    """Read the latest Send into notes.json and captions.json. Safe to run any number of times."""
    folder = Path(folder).resolve()
    state, answers = read_json(folder / STATE, None), read_json(folder / "answers.json", None)
    if not state or not answers:
        return 0
    if answers.get("sentAt", "") <= state.get("built", ""):
        return 0  # sent before this build: it was read then, and the new round has nothing from the reviewer yet
    number = state["round"]
    current = {key: item["versions"][-1]["id"] for key, item in state["items"].items() if item.get("versions")}
    found = []
    old = is_old(state.get("package", ""))
    for shown, text in answers.get("notes", {}).items() if old else []:  # 1.3.0: a note box per item, a line a note
        item = shown.removesuffix("-earlier")
        versions = state["items"][item].get("versions", [])
        version = versions[-2 if shown != item else -1]["id"] if versions else None
        for line in filter(None, (l.strip() for l in text.splitlines())):
            timed = re.match(r"(\d{1,3}):([0-5]\d(?:\.\d+)?)(?![\d:])[\s,:-]*(.+)", line)
            found.append({"id": hashlib.sha1(f"{number}|{shown}|{line}".encode()).hexdigest()[:8],
                          "target": state["items"][item]["file"], "version": version,
                          "time": round(int(timed[1]) * 60 + float(timed[2]), 2) if timed else None,
                          "words": timed[3] if timed else line})
    for listed in [] if old else json.loads(run_kit("comments", folder, "--format", "json", "--stills",
                                                    folder / "stills", built=state.get("package"))):
        item, version = listed["item"], listed.get("version")
        target = state["items"][item]["file"]
        if listed.get("note"):
            found.append({"id": f"{item}:note:{version or item}", "reply_to": f"note:{version or item}", "target": target,
                          "version": version, "time": None, "words": listed["note"].strip()})
        for c in listed["comments"]:
            still = folder / "stills" / ("-".join(filter(None, [item, version, c["id"]])) + ".png")
            found.append({"id": c["id"], "reply_to": c["id"], "target": target, "version": version, "time": c.get("at"),
                          "end": c.get("to"), "frame": c.get("frame"), "words": c["text"].strip(), "said": c.get("said", ""),
                          "shapes": c.get("shapes", []), "still": f"stills/{still.name}" if still.exists() else None})
    given, comments = answers.get("answers", {}), answers.get("comments", {})

    def answered(target, time, words):
        key = hashlib.sha1(f"{number}|{target}|{words}".encode()).hexdigest()[:8]
        found.append({"id": key, "target": target, "time": time, "words": words})

    cuts = {c["key"]: c["id"] for c in state["cuts"]}
    for value in given.get("cuts", []):
        if value in cuts:
            answered(cuts[value], None, "Put this back")
    if given.get("picks"):
        answered("picks", None, "Test: " + "; ".join(state["picks"].get(k, k) for k in given["picks"]))
    for question in ("cuts", "picks"):
        if comments.get(question, "").strip():
            answered(question, None, comments[question].strip())
    saved = {r["id"]: r for r in read_json(folder / "captions.json", [])}
    changed = False
    for row in state["captions"]:
        key, note = row["id"], comments.get(f"{row['id']}-shown", "").strip()
        if note:
            answered(key, row["start"], note)
        if f"{key}-said" not in given and f"{key}-shown" not in given:
            continue
        said, shown = given.get(f"{key}-said", "").strip(), given.get(f"{key}-shown", "").strip()
        corrected = said or row["corrected"]
        on_screen = "" if key in given.get("captions-hide", []) else shown or corrected
        if (corrected, on_screen) != (row["heard"], row["heard"]) or key in saved or note:
            saved[key] = {**row, "corrected": corrected, "on_screen": on_screen, "notes": note}
            changed = True
    if changed:
        write_json(folder / "captions.json", sorted(saved.values(), key=lambda r: r["start"]))
    notes = read_json(folder / "notes.json", [])
    before = {n["id"]: n for n in notes}
    sent = {f["id"] for f in found}

    def withdrawn(note):
        """Still open, about what is on the page now, and no longer part of the latest Send."""
        if note["id"] in sent or note["state"] == "done" or note.get("question"):
            return False
        if note.get("version"):
            item = next((k for k, v in state["items"].items() if v["file"] == note["target"]), None)
            return current.get(item) == note["version"]
        return note["round"] == number

    out = [n for n in notes if n["id"] not in sent and not withdrawn(n)]
    for entry in found:
        old = before.get(entry["id"], {})
        kept = {k: old[k] for k in ("question", "reply_at") if k in old}
        out.append({**entry, **kept, "round": old.get("round", number), "state": old.get("state", "open"),
                    "evidence": old.get("evidence", "")})
    write_json(folder / "notes.json", sorted(out, key=lambda n: (n["round"], n["target"], n["time"] or 0, n["id"])))
    return len(found)


def replies_for(notes, target):
    """What the agent did about each comment on this file: done with its evidence, or a question back."""
    replies = []
    for n in notes:
        if n["target"] != target or not n.get("reply_to"):
            continue
        if n["state"] == "done":
            reply = {"to": n["reply_to"], "status": "done"}
            if n.get("evidence"):
                reply["text"] = n["evidence"]
        elif n.get("question"):
            reply = {"to": n["reply_to"], "status": "question", "text": n["question"]}
        else:
            continue
        at = n.get("reply_at", n.get("time"))
        if at is not None:
            reply["at"] = at
        replies.append(reply)
    return replies


# ---------- build, serve, check ----------

def kind_of(src):
    suffix = src.suffix.lower()
    return "video" if suffix in VIDEO else "image" if suffix in IMAGES else "audio" if suffix in AUDIO else "file"


def add_version(history, src, kind, media, key, cap_mb):
    """The item's versions, with this file as the newest when its bytes are new."""
    digest = sha256(src)
    if history and history[-1]["sha"] == digest and (media.parent / history[-1]["src"]).exists():
        return history
    version = {"id": f"v{len(history) + 1}", "sha": digest, "facts": [], "preview": False, "downloads": []}
    stem = f"{key}.{version['id']}"
    if kind == "video":
        shown, made_preview, version["facts"] = video_entry(src, media, stem, cap_mb)
        poster(shown, media / f"{stem}.poster.jpg")
        version["poster"] = f"media/{stem}.poster.jpg"
        video = next(s for s in probe(shown)["streams"] if s["codec_type"] == "video")
        num, _, den = video["r_frame_rate"].partition("/")
        version["fps"] = round(float(num) / float(den or 1), 3)
        if made_preview:
            full = media / f"{stem}-full{src.suffix.lower()}"
            link(src, full)
            version.update(preview=True, downloads=[{"label": "Full file", "src": f"media/{full.name}"}])
    else:
        shown = media / f"{stem}{src.suffix.lower()}"
        copy(src, shown)
    version["src"] = f"media/{shown.name}"
    version["facts"].append(size_of(src))
    return [*history, version]


def for_1_3(page, out, round_before):
    """The 1.5.0 manifest as review-page 1.3.0 accepts it. Goes when 1.5.0 is on npm."""
    for name in ("answers.json", "answers.jsonl"):  # 1.3.0 has no versions: a new round starts with empty boxes
        if (out / name).exists():
            os.replace(out / name, out / f".round-{round_before}-{name}")
    items = []
    for item in page["items"]:
        if item["kind"] == "note":
            page["summary"] = f"{item['status']} {page['summary']}"
            continue
        cuts = item.pop("versions", [])
        item.pop("replies", None)
        items.append({**item, **{k: cuts[-1][k] for k in ("src", "poster") if k in cuts[-1]}} if cuts else item)
        if len(cuts) > 1:
            items.append({"id": f"{item['id']}-earlier", "kind": item["kind"], "title": f"{item['title']} (earlier cut)",
                          "verdict": False, **{k: cuts[-2][k] for k in ("src", "poster") if k in cuts[-2]}})
    page.pop("live", None)
    page["items"] = items
    page["summary"] = page["summary"].replace("Comment on any moment or spot, and draw on the picture if it helps.",
                                              "Start a note with a time, such as 0:12, to point at a moment.")


def build(a):
    folder = Path(a.folder).resolve()
    manifest = read_json(folder / "manifest.json", None)
    if manifest is None:
        raise SystemExit(f"review_page: no {folder / 'manifest.json'}; run deliver.py or thumbnail.py render first")
    project = Path(a.project).resolve() if a.project else folder.parent
    out = Path(a.out).resolve() if a.out else project / "review"
    media = out / "media"
    media.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    sync(out)  # read what was sent on the page as it stands, before this build replaces it
    spec = package()
    previous = read_json(out / STATE, {})
    number = previous.get("round", 0) + 1
    notes = read_json(out / "notes.json", [])
    captions = caption_rows(folder, read_json(out / "captions.json", []))
    spoken = [{"at": c["start"], "text": c["on_screen"]} for c in captions if c["on_screen"]]
    variants = [e["variant"] for e in manifest]
    items, state = [], {}
    for entry in manifest:
        src = folder / entry["file"]
        if not src.is_file():
            raise SystemExit(f"review_page: the manifest lists {src}, which is not there")
        kind = kind_of(src)
        key = slug(entry["variant"] + (f"-{src.suffix[1:]}" if variants.count(entry["variant"]) > 1 else ""))
        title = entry.get("title") or f"{entry['variant'].replace('-', ' ').capitalize()}: {src.name}"
        item = {"id": key, "kind": kind, "title": title, "verdict": False}
        state[key] = {"file": entry["file"]}
        if kind == "file":
            shown = media / f"{key}{src.suffix.lower()}"
            copy(src, shown)
            item.update(src=f"media/{shown.name}", facts=[size_of(src)])
        else:
            history = add_version(previous.get("items", {}).get(key, {}).get("versions", []), src, kind, media, key, a.phone_mb)
            if kind != "image" and spoken:
                history[-1]["transcript"] = spoken
            state[key]["versions"] = history
            latest = history[-1]
            item["versions"] = [{k: v[k] for k in ("id", "src", "poster", "fps", "transcript") if k in v} for v in history]
            item["facts"] = latest["facts"]
            if latest["downloads"]:
                item["downloads"] = latest["downloads"]
            if latest["preview"] or entry.get("preview"):
                item["status"] = "This is a preview, not the master."
            if kind == "video" and not records.passed(sha256(src), project):
                seen = records.last_check(sha256(src), project)
                item["title"] = f"Draft: {title}"
                item["status"] = item.get("status", "This is a draft.") + " " + (f"{len(seen['failed'])} of {seen['gates']} checks found something: {', '.join(seen['failed'])}."
                                                                                if seen else "Its checks haven't run yet.")
            replies = replies_for(notes, entry["file"])
            if replies:
                item["replies"] = replies
        items.append(item)
    cuts = cut_rows(project / "cut" / "edl.json")
    picks = ([(f"pick-{i['id']}", i["title"]) for i in items]
             if len(items) > 1 and all(i["kind"] == "image" for i in items) and all(e.get("title") for e in manifest) else [])
    title = a.title or f"Review: {project.name}"
    page = {"id": slug(title, lower=True), "title": title,
            "summary": "Here are the files. Comment on any moment or spot, and draw on the picture if it helps.",
            "questions": questions_for(captions, cuts, picks), "items": items}
    if a.now:
        note = {"id": "now", "kind": "note", "title": "Still working", "status": a.now}
        if a.progress is not None:
            note["progress"] = a.progress
        page.update(live=True, items=[note, *items])
    if is_old(spec):
        if not os.environ.get("EDITBAY_REVIEW_PAGE_PACKAGE"):
            print(f"review-page {VERSION} is not on npm; building with {FALLBACK} (no drawings, versions or replies)")
        for_1_3(page, out, number - 1)
    write_json(out / ".manifest.json", page)
    try:
        listed = Path(os.path.relpath(folder / "manifest.json", out)).as_posix()
    except ValueError:  # another drive: no relative path exists
        listed = str(folder / "manifest.json")
    run_kit("build", out / ".manifest.json", "--out", out, built=spec)
    write_json(out / STATE, {"round": number, "manifest": listed, "items": state, "captions": captions, "cuts": cuts,
                             "picks": dict(picks), "package": spec, "built": started})
    print(f"{out / 'index.html'}: {len(items)} items, {len(captions)} caption rows, {len(cuts)} cuts, round {number}")
    problems = check(out)
    for p in problems:
        print("FAIL", p)
    if not problems:
        print(f"serve it: {sys.executable} {os.path.abspath(__file__)} serve \"{out}\"")
    return 1 if problems else 0


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def built_with(folder):
    return read_json(Path(folder) / STATE, {}).get("package")


def start(folder, port, extra=(), **kwargs):
    """The package's server, in its own process group so that it and its Node child stop together."""
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    return subprocess.Popen(kit("serve", folder, "--port", port, *extra, built=built_with(folder)), **group, **kwargs)


def stop(proc):
    if proc.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=30)


def answering(proc, url, seconds=180):
    """Wait for the server; the first npx run downloads the package."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and proc.poll() is None:
        try:
            with urllib.request.urlopen(url, timeout=5):
                return True
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            time.sleep(0.3)
    return False


def serve(a):
    folder = Path(a.folder).resolve()
    extra = (["--base", a.base] if a.base else []) + [x for host in a.allow_host for x in ("--allow-host", host)]

    def end(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, end)
    run_kit("--help", built=built_with(folder))  # fetch the package, or say how to
    proc = start(folder, a.port or free_port(), extra)
    answers, seen = folder / "answers.json", None
    try:
        while proc.poll() is None:
            stamp = answers.stat().st_mtime_ns if answers.exists() else None
            if stamp != seen:
                seen = stamp
                try:
                    count = sync(folder)
                except SystemExit as e:  # keep serving: what was sent is safe in answers.json
                    print(e, flush=True)
                    continue
                if stamp:
                    print(f"{count} notes saved to {folder / 'notes.json'}", flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop(proc)
    return proc.returncode or 0


def check(folder):
    """Serve the page and ask for its media the way a phone does."""
    folder = Path(folder).resolve()
    state, page = read_json(folder / STATE, None), read_json(folder / "review.json", None)
    if not state or not page:
        raise SystemExit(f"review_page: {folder} holds no built page; run build")
    problems = []
    expected = len(read_json(folder / state["manifest"], []))
    items = [i for i in page.get("items", []) if i["id"] in state["items"]]
    if len(items) != expected:
        problems.append(f"{len(items)} items, the manifest has {expected}; run build again")
    media = [m for i in page.get("items", []) for m in [i, *i.get("versions", [])]]
    urls = {u for m in media for u in (m.get("src"), m.get("poster"), *(d["src"] for d in m.get("downloads", []))) if u}
    port = free_port()
    proc = start(folder, port, stdout=subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}/"
        if not answering(proc, base):
            return [*problems, f"the server did not start: {' '.join(kit('serve', folder, built=state.get('package')))}"]
        for url in sorted(urls):
            try:
                with urllib.request.urlopen(urllib.request.Request(base + quote(url), headers={"Range": "bytes=0-1"}),
                                            timeout=30) as reply:
                    status = reply.status
            except urllib.error.HTTPError as error:
                status = error.code
            if status != 206:
                problems.append(f"{url}: answered {status} to a range request, expected 206")
    finally:
        stop(proc)
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("folder"); b.add_argument("--out", type=output_path); b.add_argument("--title")
    b.add_argument("--project"); b.add_argument("--phone-mb", type=float, default=200)
    b.add_argument("--now", help="what is still being made; the page updates itself"); b.add_argument("--progress", type=float)
    s = sub.add_parser("serve"); s.add_argument("folder"); s.add_argument("--port", type=int, default=8765)
    s.add_argument("--base"); s.add_argument("--allow-host", action="append", default=[])
    for name in ("notes", "check"):
        sub.add_parser(name).add_argument("folder")
    a = ap.parse_args()
    if a.cmd == "build":
        return build(a)
    if a.cmd == "serve":
        return serve(a)
    if a.cmd == "notes":
        print(f"{sync(a.folder)} notes from this round in {Path(a.folder) / 'notes.json'}")
        return 0
    problems = check(a.folder)
    for p in problems:
        print("FAIL", p)
    print(f"{'FAIL' if problems else 'PASS'}: {a.folder}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
