"""What editbay itself did to a project's files, one sealed line per event.

A line is written by the tool that did the work: verify_report.py (check), critic_gate.py (critic-open, critic-verdict) and
deliver.py (deliver). Readers count only lines whose seal fits, so a report, a round or a manifest typed by hand stands for
nothing. The seal keeps a line whole; it is no lock against somebody who sets out to fake one.
Files: <project>/.editbay/records.jsonl, and records.jsonl beside the user's config (EDITBAY_RECORDS names another), which knows a passed file wherever a copy
of it lies.

Import: records.add(project, "check", sha256=..., verdict="PASS"), records.read(project), records.passed(sha256, project)
Why: one run typed a critic round's inputs.json and rounds.json itself because the opening command refused a render that had
not passed, and nothing downstream could tell (2026-12-29).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from pathlib import Path

NAME = "records.jsonl"


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def seal(entry):
    body = json.dumps({k: v for k, v in entry.items() if k != "seal"}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"editbay record\n{body}".encode()).hexdigest()[:24]


def project_file(project):
    return os.path.join(os.path.abspath(project), ".editbay", NAME)


def user_file():
    if os.environ.get("EDITBAY_RECORDS"):
        return os.environ["EDITBAY_RECORDS"]
    config = os.environ.get("EDITBAY_CONFIG") or "~/.config/editbay/config.json"
    return os.path.join(os.path.dirname(os.path.abspath(os.path.expanduser(config))), NAME)


def session_file(session, kind):
    return Path(user_file()).parent / "sessions" / f"{re.sub(r'[^A-Za-z0-9-]', '', session) or 'none'}.{kind}"


def session_projects(session):
    path = session_file(session, "projects")
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


def used(project):
    """The agent session that runs this works in this project: stop_check.py looks at it when the session's turn ends."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if session and str(project) not in session_projects(session):
        path = session_file(session, "projects")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{project}\n")


def lines(path):
    """(entries whose seal fits, how many lines had none that does)."""
    good, odd = [], 0
    try:
        with open(path, encoding="utf-8") as fh:
            for line in filter(str.strip, fh):
                try:
                    entry = json.loads(line)
                    fits = entry.get("seal") == seal(entry)
                except (ValueError, AttributeError):
                    fits = False
                if fits:
                    good.append(entry)
                else:
                    odd += 1
    except OSError:
        pass
    return good, odd


def add(project, event, **facts):
    used(os.path.abspath(project))
    entry = {"event": event, "when": datetime.datetime.now().isoformat(timespec="milliseconds"), "project": os.path.abspath(project),
             "brief": os.path.isfile(os.path.join(project, "EDIT.md")), **facts}
    entry["seal"] = seal(entry)
    # The user's file answers one question, "did these bytes pass?", so it holds the checks alone.
    for path in [project_file(project), *([user_file()] if event == "check" else [])]:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read(project, event=None):
    return [e for e in lines(project_file(project))[0] if event in (None, e["event"])]


def last_check(digest, project=None, anywhere=True):
    """The newest check of exactly these bytes in this project. Without one, and with `anywhere`, the newest on this machine; a check in
    the folder of a project comes before one of a loose copy, which had no script, notes or cut list to be held against."""
    of = lambda path: sorted((e for e in lines(path)[0] if e["event"] == "check" and e.get("sha256") == digest), key=lambda e: e["when"])
    own = of(project_file(project)) if project else []
    if own or not anywhere:
        return own[-1] if own else None   # of two in one moment, the one written last
    known = of(user_file())
    return ([e for e in known if e.get("brief")] or known or [None])[-1]


def passed(digest, project=None):
    entry = last_check(digest, project)
    return bool(entry) and entry["verdict"] == "PASS"
