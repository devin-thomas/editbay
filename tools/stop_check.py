#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Before an agent ends its turn: is there a video in deliver/ that never passed its checks?

The plugin's Stop hook (hooks/hooks.json) runs it with the hook's JSON on standard input. It looks at the projects this session
used `editbay` in and at the folder the session is in, and only at videos this session put there. One whose exact bytes have no
passed check (tools/records.py) sends the agent back once, with the command that checks and delivers. A turn that waits for a check
or a delivery in the background ends as it is.

Why: 2 of 6 agents given a small video and these skills read that `editbay go` makes `deliver/`, fixed the render, and copied it there
by hand unchecked; one had a loudness fault (2026-12-30). Two real music videos went out the same way that week.
"""
import datetime
import json
import re
import sys
from pathlib import Path

import records

VIDEO = (".mp4", ".mov", ".webm", ".mkv")
MARKS = (".editbay", "editbay.json", "EDIT.md", "request.md")


def began(transcript):
    """When the session's first line was written; without a transcript, twelve hours ago."""
    try:
        with open(transcript, encoding="utf-8") as fh:
            for _, line in zip(range(50), fh):
                stamp = json.loads(line).get("timestamp")
                if stamp:
                    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return datetime.datetime.now().timestamp() - 12 * 3600


def unchecked(project, since):
    """The videos put in deliver/ since then whose bytes have not passed. deliver/share/ holds share.py's smaller copies of them."""
    placed = lambda p: max(p.stat().st_mtime, p.stat().st_ctime)   # a copy may keep the older time of its source
    found = [p for p in (project / "deliver").rglob("*") if p.suffix.lower() in VIDEO and p.is_file() and placed(p) >= since
             and p.relative_to(project / "deliver").parts[0] != "share"]
    return [(p, digest) for p in found if not records.passed(digest := records.sha256(p), project)]


def main():
    event = json.load(sys.stdin)
    if any(re.search(r"editbay|verify_report|deliver\.py", json.dumps(task)) for task in event.get("background_tasks") or []):
        return   # the check or the delivery is running; its end wakes the agent
    here, told = Path(event.get("cwd") or "."), records.session_file(event.get("session_id") or "none", "told")
    projects = [Path(p) for p in records.session_projects(event.get("session_id") or "none")]
    projects += [p for p in (here, *here.parents) if any((p / m).exists() for m in MARKS)][:1]
    said = set(told.read_text(encoding="utf-8").split()) if told.is_file() else set()
    since, open_ones = began(event.get("transcript_path") or ""), []
    for project in dict.fromkeys(p.resolve() for p in projects if p.is_dir()):
        open_ones += [(project, p, d) for p, d in unchecked(project, since) if d not in said]
    if not open_ones:
        return
    told.parent.mkdir(parents=True, exist_ok=True)
    with open(told, "a", encoding="utf-8") as fh:
        fh.write("".join(f"{d}\n" for _, _, d in open_ones))
    command = f'uv run "{Path(__file__).resolve().parent / "editbay.py"}"'
    lines = [f"{p.relative_to(project).as_posix()} in {project} never passed its checks: no check of these exact bytes is on record. "
             + (f'Run: {command} go "{project}"' if (project / "EDIT.md").is_file() else f'Run: {command} new "{project}" --kind music|promo|explainer|talk, then: {command} go "{project}"')
             for project, p, _ in open_ones]
    print(json.dumps({"decision": "block", "reason": "\n".join(
        [*lines, "It checks the render, says what to repair, and makes deliver/ itself. Do the step it stops at and run it again until it prints \"The video is out\"."])}))


if __name__ == "__main__":
    main()
