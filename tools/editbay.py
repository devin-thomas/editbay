#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Run a video from the request to the delivered files. It reads the project's folder, does every step that is a command, and
prints the one step that is yours with its instructions.

Usage:
  editbay new DIR --kind music|promo|explainer|talk [--request FILE|-] [--title T] [--picture rendered] [--watched-on phone]
                                 the creator's messages are in DIR/request.md, or in FILE; what the folder already holds stays
  editbay next [DIR]             where the project stands and the one open step. It changes nothing
  editbay go [DIR]               do the open steps until one is yours (exit 1, with what to do) or the video is out (exit 0)
  editbay set KEY=VALUE ... [DIR]    name something once; every later step has it (`editbay set` lists the keys)
  editbay shots [DIR|FILE]       what every shot shows, as text: a video read without opening a picture
  editbay pass FILE ...          exit 0 when these exact bytes passed every check here, wherever the copy lies
  editbay log [DIR]              what editbay did in this project
  editbay tools [WORD]           every script with its one line
  editbay tool NAME ARGS ...     run one: editbay tool loudness renders/a.mp4 --target -14
DIR is the project folder, or any folder inside it; the current folder without one.

The steps: brief, video, check, critic (promo, music, explainer), deliver, page, close. A step is done when the files say so:
the check of these exact bytes, the critic round this command opened, the delivery made from this very file. Those are in
.editbay/records.jsonl, which the tools write (tools/records.py). A new render opens the steps after it again.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Callable

os.environ.setdefault("EDITBAY_FFPIN_NOTED", "1")   # the tools it runs name their ffmpeg; asking where a video stands doesn't
import edit_brief  # noqa: E402
import edit_project  # noqa: E402
import records  # noqa: E402
import shot_text  # noqa: E402
from edit_project import read_json, read_text, sha256  # noqa: E402

os.environ.pop("EDITBAY_FFPIN_NOTED")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KINDS = ("music", "promo", "explainer", "talk")
CRITIC_KINDS = KINDS[:3]
VIDEO = (".mp4", ".mov", ".webm", ".mkv")

KEYS = {
    "kind": f"what the piece is: {', '.join(KINDS)}",
    "video": "the finished render to check and deliver (needed when renders/ holds more than one)",
    "reference": "for a promo: the video it has to stand next to; several with commas",
    "file.NAME": "another file to deliver beside the master: file.vertical=renders/vertical.mp4",
    "title": "the title on the delivery, the page and the posts",
    "summary": "one or two sentences for the description",
    "credit": "a credit line, such as Music: ...",
    "platform": "where it will be posted, with commas: youtube,tiktok",
    "words": "the word timings captions are made from",
    "thumbs": "moments to take thumbnail candidates from, in seconds with commas",
    **{k: "an input of the checks that its folder doesn't already tell" for k in edit_project.INPUTS},
}


def die(text):
    raise SystemExit(f"editbay: {text}")


def shown(argv):
    return subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)


def script(name, *args):
    """The command line of a tool, through uv so that it gets the packages it declares."""
    uv = shutil.which("uv")
    return [*([uv, "run", "-q"] if uv else [sys.executable]), str(HERE / f"{name}.py"), *map(str, args)]


def section(skill, heading):
    """One part of a skill, by the start of its heading: the text of a step lives in one place."""
    text = read_text(ROOT / "skills" / skill / "SKILL.md")
    m = re.search(rf"^## {re.escape(heading)}.*?(?=^## |\Z)", text, re.M | re.S)
    if not m:
        die(f"skills/{skill}/SKILL.md has no part that starts with '{heading}'")
    here = lambda link: f"]({ROOT / 'skills' / skill / link[1]})"
    return re.sub(r"\]\((?!https?:)([^)#]+)\)", here, m[0].strip()).replace("$EB", str(ROOT))


@dataclass(frozen=True)
class State:
    done: bool
    why: str
    do: tuple = ()     # the command that does this step, when it is a command
    guide: str = ""    # what to do, when the step is the agent's


class Job:
    """A project folder, read fresh for every command."""

    def __init__(self, folder):
        self.root = find_job(folder)
        records.used(str(self.root))
        self.config = read_json(self.path("editbay.json"), {}) or {}
        self.settings = self.config.get("job") or {}

    def path(self, *parts):
        return Path(self.root, *parts)

    def get(self, key, default=""):
        return self.settings.get(key, default)

    def listed(self, key):
        return [v.strip() for v in str(self.get(key)).split(",") if v.strip()]

    @cached_property
    def videos(self):
        """The renders a finished video could be: everything in renders/ that a tool did not make from another one."""
        return sorted((p for p in self.path("renders").glob("*") if p.suffix.lower() in VIDEO and
                       not re.search(r"\.(corrected|loud|synced|restored|card|captions|ending|jumps)\.\w+$", p.name)), key=os.path.getmtime)

    @cached_property
    def video(self):
        named = self.path(self.get("video")) if self.get("video") else None
        return named if named and named.is_file() else self.videos[0] if not named and len(self.videos) == 1 else None

    @cached_property
    def digest(self):
        return sha256(self.video)

    @cached_property
    def check(self):
        return records.last_check(self.digest, self.root, anywhere=False)

    @cached_property
    def project(self):
        return edit_project.Project(str(self.video), root=str(self.root))

    @cached_property
    def title(self):
        return self.get("title") or re.sub(r"^# EDIT:\s*", "", (read_text(self.path("EDIT.md")).splitlines() or [""])[0]).strip() or self.root.name


def find_job(folder):
    """The project around a folder."""
    here = Path(folder).resolve()
    here = here if here.is_dir() else here.parent
    for place in (here, *here.parents):
        if (place / "EDIT.md").is_file() or "job" in (read_json(place / "editbay.json", {}) or {}):
            return place
    has = (here / "request.md").is_file()
    die(f"{here} is not an editbay project yet. Make it one, with what it holds: editbay new {'.' if here == Path.cwd() else here}"
        f"{'' if has else ' --request FILE'} --kind {'|'.join(KINDS)}"
        + ("" if has else "   (FILE: the creator's messages, word for word)"))


# --- the steps ------------------------------------------------------------------------------------------------------

def brief(job):
    guide = section("video-director", "2. Write the brief")
    if job.get("kind") not in KINDS:
        return State(False, "the kind of piece is not set", guide=f"Say what the piece is: editbay set kind={'|'.join(KINDS)}")
    r = subprocess.run(script("edit_brief", "check", job.path("EDIT.md")), capture_output=True, text=True, encoding="utf-8", errors="replace")
    said = [line for line in (r.stdout + r.stderr).splitlines() if line.strip()]
    if any("run `edit_brief.py start" in line for line in said):
        return State(False, "request.md has sentences the brief doesn't", do=tuple(script("edit_brief", "start", job.path("EDIT.md"))))
    route = re.search(r"^## Route and machines\s*$(.*?)(?=^## |\Z)", read_text(job.path("EDIT.md")), re.M | re.S)
    if r.returncode:
        return State(False, said[-1], guide="\n".join([*said[:-1], "", guide]))
    if not route or not route[1].strip():
        return State(False, "EDIT.md names no route", guide=section("video-director", "4. Route"))
    return State(True, said[-1])


def video(job):
    if job.video:
        return State(True, f"{job.video.name}, {job.digest[:12]}")
    if job.get("video"):
        return State(False, f"{job.get('video')} is not there", guide="Render it, or name the finished file: editbay set video=renders/NAME.mp4")
    if job.videos:
        return State(False, f"renders/ holds {len(job.videos)} videos", guide="Name the finished one: "
                     + "\n".join(f"  editbay set video=renders/{p.name}" for p in reversed(job.videos)))
    route = re.search(r"^## Route and machines\s*$(.*?)(?=^## |\Z)", read_text(job.path("EDIT.md")), re.M | re.S)
    return State(False, "nothing is rendered yet", guide="\n\n".join([
        "The route in EDIT.md, one skill at a time, each to its Done when:\n" + route[1].strip(),
        section("video-director", "3. Gather the inputs"), section("video-director", "5. First draft")]))


def check(job):
    run = tuple(script("verify_report", job.video, "--project", job.root))
    if not job.check:
        return State(False, "these exact bytes were never checked", do=run)
    if job.check.get("against") != job.project.held_against():
        return State(False, "what these bytes are checked against has changed since", do=run)
    if job.check["verdict"] == "PASS":
        return State(True, f"{job.check['gates']} of {job.check['gates']} passed at {job.check['when'][11:16]}")
    report = read_json(job.check["report"], {}) or {}
    rows = [g for g in report.get("gates", []) if g["status"] == "FAIL"] if report.get("sha256") == job.digest else []
    if not rows or unread(job):
        return State(False, "the last check found faults and what it read has changed since", do=run)
    faulty = [g for g in rows if g["gate"] != "look"]   # the shots of a render that has to change are looked at once it has
    parts = [f"{g['gate']}:\n" + "\n".join(f"  {f}" for f in g["faults"][:6]) + (f"\n  and {len(g['faults']) - 6} more in {job.check['report']}" if len(g["faults"]) > 6 else "")
             + f"\n  next: {g['next']}" for g in faulty or rows]
    blank = report["shots"] - report["shots_described"] if "shots_described" in report else 0
    return State(False, f"{len(rows)} of {job.check['gates']} checks found something: {', '.join(g['gate'] for g in rows)}"
                 + (f"; {blank} of {report['shots']} shots are not described" if blank else ""),
                 guide="\n\n".join([*parts, *(["A repair that wrote another file is named, then checked: editbay set video=renders/NAME.mp4"] if faulty else []), section("render-verify", "4. Repair" if faulty else "3. Look at every shot")]))


def unread(job):
    """Something the failed gates read was written after the report: LOOK.md, the brief, the notes, the beat sheet."""
    then, looked = job.check.get("began", 0), job.check.get("look", {})   # the check writes in LOOK.md itself, so its content tells
    for page in {os.path.join(os.path.dirname(job.check["report"]), "LOOK.md"), str(job.path("qa", "LOOK.md")), *looked}:
        if os.path.isfile(page) and sha256(page) != looked.get(page):
            return True
    read = [job.path("EDIT.md"), job.path("request.md"), job.path("editbay.json"),
            job.path("review", "notes.json"), *job.path("beats").glob("*.json"), *job.path("captions").glob("*"), *job.path("cut").glob("*.json"),
            *job.path("narration").rglob("*.json"), job.path("script.md"), *HERE.glob("*.py")]
    return any(p.is_file() and p.stat().st_mtime > then for p in read)


def critic(job):
    root = job.path("qa", "critic")
    if job.get("kind") not in CRITIC_KINDS and not records.read(job.root, "critic-open"):
        return State(True, f"a {job.get('kind')} piece goes out without critic rounds")
    limits = read_json(root / "rounds.json", {}) or {}
    rounds, verdicts = records.read(job.root, "critic-open"), records.read(job.root, "critic-verdict")
    shipped = next((v for v in verdicts if v["verdict"] == "SHIP"), None)
    if shipped:   # it ends the rounds: what the creator asks for afterwards is checked, and not criticised again
        return State(True, f"round {shipped['round']}: SHIP")
    if limits.get("stop_at") and datetime.datetime.now() >= datetime.datetime.fromisoformat(limits["stop_at"]):
        left = verdicts[-1]["blockers"] if verdicts else []
        return State(True, f"the stop time {limits['stop_at']} has passed" + (f"; still open, for the hand-over: {'; '.join(left)}" if left else ""))
    last = rounds[-1] if rounds else None
    judged = next((v for v in reversed(verdicts) if last and v["round"] == last["round"]), None)
    folder = root / f"round-{last['round']}" if last else None
    if last and not judged:
        findings = folder / "findings.md"
        if findings.is_file():
            return State(False, f"round {last['round']} has its findings", do=tuple(script("critic_gate", root, "--verdict")))
        return State(False, f"round {last['round']} is open and has no findings", guide=f"Round folder: {folder}\n\n" + section("film-critic", "2. Dispatch one fresh critic").replace("$FC", str(ROOT / "skills/film-critic")))
    if judged and judged["sha256"] == job.digest:
        if judged["verdict"].startswith("STOP"):
            return State(False, f"round {last['round']}, the last one, left {len(judged['blockers'])} open", guide="\n".join(judged["blockers"]) + "\n\nFix each one and render again. No round follows this one: the check on the new file does.")
        return State(False, f"round {last['round']}: one more pass", guide="\n".join(judged["blockers"]) + "\n\n" + section("film-critic", "3. Fix the blockers"))
    if judged and (judged["verdict"].startswith("STOP") or len(rounds) >= limits.get("cap", 3)):
        return State(True, f"{len(rounds)} round{'s' * (len(rounds) > 1)} used, and the video was rendered again after the last")
    if job.get("kind") == "promo" and not job.listed("reference"):
        return State(False, "a promo is judged beside a video it wants to stand next to", guide="Name one: editbay set reference=refs/a.mp4")
    kind = {"music": "promo" if job.listed("reference") else "music"}.get(job.get("kind"), job.get("kind"))
    return State(False, f"round {(last['round'] if last else 0) + 1} is next",
                 do=tuple(script("critic_gate", root, "--render", job.video, "--kind", kind, *(x for r in job.listed("reference") for x in ("--reference", job.path(r))))))


def leaving(job):
    """{variant: file} of what goes out."""
    return {"master": job.video, **{k[5:]: job.path(v) for k, v in job.settings.items() if k.startswith("file.")}}


def delivery(job):
    """The newest delivery made from these very files, with the settings of now, that still holds what was delivered."""
    files = leaving(job)
    if not all(p.is_file() for p in files.values()):
        return None
    wanted, args = {sha256(p) for p in files.values()}, order(job)
    for entry in reversed(records.read(job.root, "deliver")):
        if wanted <= set(entry["sources"]) and entry.get("args") == args and all(Path(entry["out"], f).is_file() and sha256(Path(entry["out"], f)) == d
                                                  for f, d in entry["files"].items() if f.lower().endswith(VIDEO)):
            return entry
    return None


def names(job, files):
    """{variant: file name} from the brief, which names what is delivered: deliver/NAME-vertical.mp4 is the vertical, and the one left is
    the master."""
    free = {Path(f).name for row in edit_brief.table(read_text(job.path("EDIT.md")), "The request") if len(row) > 2
            for f in edit_brief.files_in(row[2]) if re.search(r"(^|/)deliver/[^/]+$", f) and f.lower().endswith(VIDEO)}
    found = {}
    for variant, path in sorted(files.items(), key=lambda f: f[0] == "master"):
        mine = [n for n in sorted(free) if Path(n).suffix.lower() == path.suffix.lower() and (variant == "master" or variant.lower() in n.lower())]
        if len(mine) == 1:
            found[variant] = mine[0]
            free.discard(mine[0])
    return found


def order(job):
    """The arguments of deliver.py for this job."""
    files = leaving(job)
    words = job.get("words") or next((p for p in ("cut/words.cut.json", "narration/words.words.json") if job.path(p).is_file()), "")
    profiles = {}
    for variant, path in files.items():
        checked = job.project if variant == "master" else edit_project.Project(str(path), root=str(job.root))
        if checked.own_profiles:   # the profile it was checked with, so that nothing is made over on the way out
            profiles[variant] = checked.profile_name or "as-rendered"
    args = ["--out", job.path("deliver"), "--project", job.root, "--slug", re.sub(r"[^a-z0-9]+", "-", job.title.lower()).strip("-")[:60] or "video", "--title", job.title,
            *(x for k, p in files.items() for x in ("--file", f"{k}={p}")),
            *(x for k, n in names(job, files).items() for x in ("--asset-name", f"{k}={n}")), *(x for k, n in profiles.items() for x in ("--profile", f"{k}={n}")),
            *(x for flag in ("summary", "credit") if job.get(flag) for x in (f"--{flag}", job.get(flag))),
            *(x for p in job.listed("platform") for x in ("--platform", p)),
            *(["--words", job.path(words)] if words else []),
            *(["--thumb-from", job.video, "--thumb-at", job.get("thumbs")] if job.get("thumbs") else [])]
    return [str(a) for a in args]


def deliver(job):
    lost = [str(p) for p in leaving(job).values() if not p.is_file()]
    if lost:
        return State(False, f"not there: {', '.join(lost)}", guide=section("delivery-pack", "2. Render the variants"))
    made = delivery(job)
    if made:
        return State(True, f"{len(made['files'])} files in {made['out']}")
    return State(False, "no delivery holds these files with these settings", do=tuple(script("deliver", *order(job))))


def page(job):
    made, state = delivery(job), read_json(job.path("review", ".rows.json"), {}) or {}
    on_it = {v["sha"] for item in (state.get("items") or {}).values() for v in (item.get("versions") or [])[-1:]}
    videos = {d for f, d in made["files"].items() if f.lower().endswith(VIDEO)}
    if videos <= on_it:
        return State(True, f"{job.path('review', 'index.html')}, round {state.get('round')}")
    return State(False, "the page doesn't show this delivery", do=tuple(script("review_page", "build", made["out"], "--project", job.root, "--title", job.title)))


def close(job):
    waiting = [n for n in read_json(job.path("review", "notes.json"), []) or [] if n.get("state") != "done" and not n.get("question")]
    if waiting:
        said = "\n".join(f"- {n.get('target', '')} {n.get('time') if n.get('time') is not None else ''}: \"{n.get('words', '')}\"" for n in waiting)
        return State(False, f"{len(waiting)} of the creator's notes {'are' if len(waiting) > 1 else 'is'} open",
                     guide=f"{said}\n\n{section('video-director', '7. Revision round')}\n\nName the new render when it has another name: editbay set video=renders/NAME.mp4")
    r = subprocess.run(script("edit_brief", "check", job.path("EDIT.md"), "--finished"), capture_output=True, text=True, encoding="utf-8", errors="replace")
    said = [line for line in (r.stdout + r.stderr).splitlines() if line.strip()]
    if r.returncode:
        return State(False, said[-1], guide="\n".join([*said[:-1], "", section("video-director", "8. Deliver and close")]))
    return State(True, said[-1])


STEPS: list[tuple[str, Callable[[Job], State]]] = [("brief", brief), ("video", video), ("check", check), ("critic", critic), ("deliver", deliver),
                                                   ("page", page), ("close", close)]


def stand(folder):
    """(the job, the steps that are done with their reason, the open one or None)."""
    job, done = Job(folder), []
    for name, look in STEPS:
        state = look(job)
        if not state.done:
            return job, done, (name, state)
        done.append((name, state))
    return job, done, None


# --- the commands ---------------------------------------------------------------------------------------------------

def tell(job, done, current, already=0):
    if not already:
        print(f"{job.title}   {job.root}")
        odd = records.lines(records.project_file(job.root))[1]
        if odd:
            print(f"{odd} line{'s' * (odd > 1)} in .editbay/records.jsonl {'were' if odd > 1 else 'was'} not written by editbay and count{'s' * (odd == 1)} for nothing")
    for name, state in done[already:]:
        print(f"  done  {name:8} {state.why}")
    if current:
        print(f"  OPEN  {current[0]:8} {current[1].why}")


def finished(job):
    made = delivery(job)
    first = next(f for f in made["files"] if f.lower().endswith(VIDEO))
    opener = "ii" if sys.platform == "win32" else "open" if sys.platform == "darwin" else "xdg-open"
    print(f'\nThe video is out. Watch this:\n  {opener} "{Path(made["out"], first)}"\nReview page: {job.path("review", "index.html")}\nWhat is left is '
          f"yours: put the page where the creator can open it, send the link, and run skill-retro ({shown(script('retro_scan', job.root))}).")


def cmd_next(a):
    job, done, current = stand(a.folder)
    tell(job, done, current)
    if not current:
        finished(job)
        return 0
    state = current[1]
    print(f"\nnext: editbay go     (it runs {shown(list(state.do))})" if state.do else f"\n{state.guide}")
    return 1


def cmd_go(a):
    seen = 0
    while True:
        job, done, current = stand(a.folder)
        tell(job, done, current, seen)
        seen = len(done)
        if not current:
            finished(job)
            return 0
        name, state = current
        if not state.do:
            print(f"\n{state.guide}\n\nThen: editbay go")
            return 1
        print(f"\n$ {shown(list(state.do))}", flush=True)
        code = subprocess.run(state.do).returncode
        now = dict(STEPS)[name](Job(a.folder))
        if not now.done and now.do == state.do:
            print(f"\nThe {name} step stopped (exit {code}). Do what it says above, then: editbay go")
            return 1
        print()


def cmd_new(a):
    folder = Path(a.folder).resolve()
    source = a.request or folder / "request.md"
    text = sys.stdin.read() if a.request == "-" else read_text(source)
    if not text.strip():
        die(f"{source} is empty or not there: it holds the creator's messages, word for word")
    folder.mkdir(parents=True, exist_ok=True)
    request = folder / "request.md"
    if request.is_file() and request.read_text(encoding="utf-8").strip() != text.strip():
        die(f"{request} holds another request. Add a new message to that file and run `editbay go`, or give this video its own folder")
    request.write_text(text, encoding="utf-8")
    write_settings(folder, {"kind": a.kind, **({"title": a.title} if a.title else {})})
    extra = [x for flag, v in (("--title", a.title), ("--watched-on", a.watched_on), ("--frame", a.frame), ("--picture", a.picture)) if v for x in (flag, v)]
    if subprocess.run(script("edit_brief", "start", folder / "EDIT.md", *extra)).returncode:
        return 1
    return cmd_next(argparse.Namespace(folder=folder)) and 0


def write_settings(root, new):
    path = Path(root, "editbay.json")
    config = read_json(path, {}) or {}
    if path.is_file() and not isinstance(config, dict) or not config and read_text(path).strip() not in ("", "{}"):
        die(f"{path} is not valid JSON, so nothing was written. Repair it, then run this again")
    for key, value in new.items():
        place = config.setdefault("check" if key in edit_project.INPUTS else "job", {})
        if value:
            place[key] = value
        else:
            place.pop(key, None)
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def cmd_set(a):
    pairs = [w for w in a.words if "=" in w]
    folders = [w for w in a.words if "=" not in w]
    if not pairs:
        print("\n".join(f"{k:10} {v}" for k, v in KEYS.items()))
        return 0
    job, new = Job(folders[0] if folders else "."), {}
    for pair in pairs:
        key, value = pair.split("=", 1)
        if key not in KEYS and not re.fullmatch(r"file\.[\w-]+", key):
            die(f"no key '{key}'; `editbay set` lists them")
        if key == "kind" and value not in KINDS:
            die(f"kind is one of {', '.join(KINDS)}")
        if value and (key in ("video", "words", *edit_project.INPUTS) or key.startswith("file.")):
            value = inside(job, value)
        elif value and key == "reference":
            value = ",".join(inside(job, v.strip()) for v in value.split(","))
        new[key] = value
    write_settings(job.root, new)
    print("\n".join(f"{k} = {v}" if v else f"{k} is cleared" for k, v in new.items()))
    return 0


def inside(job, name):
    """A file named from the current folder or from the project, as the project's own path to it."""
    found = next((p.resolve() for p in (Path(name), job.path(name)) if p.exists()), None)
    if not found:
        die(f"there is no {name}, here or in {job.root}")
    return found.relative_to(job.root).as_posix() if found.is_relative_to(job.root) else str(found)


def cmd_shots(a):
    if os.path.isfile(a.place):
        entry = records.last_check(sha256(a.place), edit_project.find_root(a.place))
    else:
        job = Job(a.place)
        entry = job.check if job.video else die(f"{job.root} has no one video yet: editbay next")
    report = read_json(entry["report"], {}) or {} if entry else {}
    if "shot_table" not in report or report["sha256"] != entry["sha256"]:
        die("these exact bytes have no list of shots yet: editbay go makes it")
    print(f"{Path(entry['video']).name}: {report['shots_described']} of {report['shots']} shots described")
    for s in report["shot_table"]:
        print(f"{s['shot']:4}  {shot_text.span(s)}  {s['shows']}")
    return 0


def cmd_pass(a):
    worst = 0
    for name in a.files:
        if not os.path.isfile(name):
            print(f"FAIL {name}: no such file")
            worst = 1
            continue
        entry = records.last_check(sha256(name), edit_project.find_root(name))
        if entry and entry["verdict"] == "PASS":
            print(f"PASS {name}: {entry['gates']} checks on these bytes, {entry['when'][:16].replace('T', ' ')}")
        else:
            worst = 1
            print(f"FAIL {name}: " + (f"its checks found something: {', '.join(entry['failed'])}. {entry['report']}" if entry else
                                      "these bytes were never checked. In its project: editbay go"))
    return worst


def cmd_log(a):
    for e in records.read(Job(a.folder).root):
        facts = {"check": lambda: f"{e['verdict']} {Path(e['video']).name} {e['sha256'][:12]}, {e['gates']} gates" + (f", failed {', '.join(e['failed'])}" if e["failed"] else ""),
                 "critic-open": lambda: f"round {e['round']} on {e['sha256'][:12]}", "critic-verdict": lambda: f"round {e['round']}: {e['verdict']}",
                 "deliver": lambda: f"{len(e['files'])} files to {e['out']}"}
        print(f"{e['when'][:19].replace('T', ' ')}  {e['event']:14} {facts[e['event']]()}")
    return 0


def tool_lines():
    for path in sorted(HERE.glob("*.py")):
        text = read_text(path)
        if '__name__ == "__main__"' in text and path.stem != "editbay":
            doc = re.search(r'"""(.+?)(?:\n\n|""")', text, re.S)
            yield path.stem, re.split(r"(?<=[.:])\s", " ".join(doc[1].split()))[0] if doc else ""


def cmd_tools(a):
    for name, line in tool_lines():
        if (a.word or "").lower() in f"{name} {line}".lower():
            print(f"{name:26} {line}")
    return 0


def cmd_tool(name, args):
    names = [n for n, _ in tool_lines()]
    name = name.removesuffix(".py")
    if name not in names:
        die(f"no tool '{name}'; `editbay tools WORD` finds one")
    return subprocess.run(script(name, *args)).returncode


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:2] == ["tool"] and len(sys.argv) > 2:
        return cmd_tool(sys.argv[2], sys.argv[3:])   # everything after the name is the tool's own
    ap = argparse.ArgumentParser(prog="editbay", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")
    add = lambda name, run, text: (p := sub.add_parser(name, help=text), p.set_defaults(run=run))[0]
    p = add("new", cmd_new, "start a project from the creator's words")
    p.add_argument("folder"); p.add_argument("--request"); p.add_argument("--kind", required=True, choices=KINDS); p.add_argument("--title")
    p.add_argument("--picture", choices=edit_brief.PICTURES); p.add_argument("--watched-on"); p.add_argument("--frame")
    for name, run, text in (("next", cmd_next, "where it stands and the open step"), ("go", cmd_go, "do the open steps"), ("log", cmd_log, "what editbay did here")):
        add(name, run, text).add_argument("folder", nargs="?", default=".")
    add("set", cmd_set, "name something once").add_argument("words", nargs="*", metavar="KEY=VALUE")
    add("shots", cmd_shots, "what every shot shows, as text").add_argument("place", nargs="?", default=".", metavar="DIR|FILE")
    add("pass", cmd_pass, "did these exact bytes pass?").add_argument("files", nargs="+")
    add("tools", cmd_tools, "every script with its one line").add_argument("word", nargs="?")
    add("tool", cmd_tools, "run one script").add_argument("word", nargs="?")
    a = ap.parse_args()
    return a.run(a)


if __name__ == "__main__":
    sys.exit(main())
