#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Open a film-critic round with everything the critic measures against, and compute its verdict (film-critic skill).

Usage:
  critic_gate.py qa/critic --render renders/review.mp4 [--kind promo --reference refs/a.mp4 ...]
                 [--cap N] [--stop-at "2026-11-28T21:00"] [--owner-quote TEXT]
  critic_gate.py qa/critic --verdict          what round N's findings.md adds up to: SHIP (exit 0), ONE MORE PASS or
                                              STOP: CAP REACHED with the open blockers (exit 1)
  critic_gate.py qa/critic --status

Opening creates qa/critic/round-N/ and prints it. The render has to have passed verify_report.py on these exact bytes; when
editbay has no record of that, it is run here. The folder gets inputs.json (render, sha256, kind, references), brief.md from
EDIT.md with the findings of the rounds before, and for each reference metrics/reference-K.json beside metrics/frames.json and
compare.md: cuts, shot lengths, frozen time, motion, joins between two still pictures and repeated layouts, the render and each
reference side by side. A round is one that this command opened (tools/records.py): --verdict judges no other.

A promo, showreel, trailer or showcase (--kind promo) is judged against a named reference, so it opens with --reference: the
question is whether a stranger would put it next to that video. Its findings.md carries a "Side by side" table, and a render
that loses more rows than it wins has a blocking finding, however clean it is. A clean file can still be a dull film: rounds that only
hunt defects never notice.

Three rounds a film. --cap lowers that; more than 3 takes --owner-quote with the owner's own words for this film. The stop
time is local; it can be moved earlier. When the rounds or the time are used up it says so, exits 1, and the kept master is
delivered with the open list.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import records
from edit_project import read_json, sha256
from edit_brief import field

HERE = Path(__file__).resolve().parent
HARD_CAP = 3
KINDS = ("explainer", "promo", "talk", "music")


def tool(name: str, *args) -> subprocess.CompletedProcess:
    uv = shutil.which("uv")
    runner = [uv, "run", "-q"] if uv else [sys.executable]
    return subprocess.run([*runner, str(HERE / name), *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace")


def existing_rounds(root: Path) -> int:
    numbers = [int(m.group(1)) for p in root.glob("round-*") if p.is_dir() and (m := re.fullmatch(r"round-(\d+)", p.name))]
    return max(numbers, default=0)


def project_of(root: Path) -> Path:
    return root.resolve().parents[1]   # <project>/qa/critic


def opened(root: Path) -> list[dict]:
    """The records of the rounds this command opened. A folder it was stopped in, or one made by hand, is no round."""
    return records.read(project_of(root), "critic-open")


def pack(folder: Path, root: Path, kind: str) -> None:
    """brief.md: what the piece is for, in the brief's fields and the creator's own sentences, and the bar it is held to."""
    text = (project_of(root) / "EDIT.md").read_text(encoding="utf-8") if (project_of(root) / "EDIT.md").is_file() else ""
    names = ["Goal", "Audience", "Why it matters to them", "Watched on", "Frame", "Length", "Delivery profile", "Brand", "Reference"]
    request = project_of(root) / "request.md"
    lines = [f"# {text.splitlines()[0].removeprefix('# EDIT:').strip() if text else project_of(root).name}", "", f"- Kind: {kind}",
             *(f"- {n}: {field(text, n)}" for n in names if field(text, n)),
             f"- Quality bar: {HERE.parent / 'skills' / 'film-critic' / 'references' / 'quality-bar.md'}", ""]
    if request.is_file():
        lines += ["## The creator's words", "", *(f"> {line}".rstrip() for line in request.read_text(encoding="utf-8").splitlines()), ""]
    (folder / "brief.md").write_text("\n".join(lines), encoding="utf-8")
    for earlier in sorted(root.glob("round-*/findings.md")):
        if earlier.parent != folder:
            shutil.copy(earlier, folder / f"{earlier.parent.name}-findings.md")


def passed_report(root: Path, render: Path) -> bool:
    """The render passed verify_report on these bytes: editbay has the record, or it is found out now."""
    if records.passed(sha256(render), project_of(root)):
        return True
    run = tool("verify_report.py", render)
    if run.returncode:
        print(f"{run.stdout}{run.stderr}\nFix these first: the critic reviews a render that passed every gate.", file=sys.stderr)
    return run.returncode == 0


def numbers(metrics: dict) -> dict:
    lengths = sorted(s["end"] - s["start"] for s in metrics["shots"])
    motion = metrics["motion_energy_by_second"]
    return {"length, s": round(metrics["duration"], 1), "cuts a minute": metrics["cuts_per_min"], "median shot, s": round(lengths[len(lengths) // 2], 2),
            "longest shot, s": round(lengths[-1], 2), "frozen, s in every 30": metrics["frozen_per_30s"],
            "motion energy": round(sum(motion) / max(1, len(motion)), 4), "joins between two still pictures": f"{metrics['static_joins']:.0%}",
            "shots that repeat a layout": f"{metrics['repeated_layouts']:.0%}"}


def compare(folder: Path, render: Path, references: list[Path]) -> None:
    (folder / "metrics").mkdir()
    columns = []
    for name, video in [("frames", render), *((f"reference-{k}", r) for k, r in enumerate(references, 1))]:
        out = folder / "metrics" / f"{name}.json"
        run = tool("frame_metrics.py", video, "--json", out)
        if not out.exists():
            sys.exit(f"critic_gate: {video} could not be measured: {run.stderr.strip()[-400:]}")
        columns.append((video.name, numbers(json.loads(out.read_text(encoding="utf-8")))))
    lines = ["| | " + " | ".join(name for name, _ in columns) + " |", "|---" * (len(columns) + 1) + "|"]
    lines += [f"| {key} | " + " | ".join(str(values[key]) for _, values in columns) + " |" for key in columns[0][1]]
    (folder / "compare.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def table(text: str, heading: str) -> list[dict]:
    """The rows of the Markdown table under a heading, keyed by its header."""
    part = re.search(rf"^##\s*{heading}[^\n]*\n(.*?)(?=^##\s|\Z)", text, re.S | re.M | re.I)
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in (part[1] if part else "").splitlines() if line.strip().startswith("|")]
    if len(rows) < 2:
        return []
    header = [h.lower() for h in rows[0]]
    return [dict(zip(header, r)) for r in rows[1:] if not re.fullmatch(r"[-: ]*", "".join(r))]


def blockers(text: str, kind: str) -> list[str]:
    """What stands between this round and SHIP."""
    found = [f"{r.get('id', '?')} at {r.get('at', '?')}: {r.get('problem', '')}" for r in table(text, "Findings") if r.get("sev", "").upper() == "P0"]
    if kind == "promo":
        rows = table(text, "Side by side")
        won = lambda who: sum(r.get("better", "").lower().startswith(who) for r in rows)
        if won("reference") > won("render"):
            lost = [f"{r.get('what', r.get('at', '?'))}: {r.get('why', '')}" for r in rows if r.get("better", "").lower().startswith("reference")]
            found.append(f"loses to its reference {won('reference')} to {won('render')}: " + "; ".join(lost))
    return found


def verdict(root: Path, state: dict) -> int:
    rounds = opened(root)
    if not rounds:
        print(f"No round here was opened by critic_gate.py. Open one: critic_gate.py {root} --render FILE", file=sys.stderr)
        return 1
    used, kind = rounds[-1]["round"], rounds[-1]["kind"]
    findings = root / f"round-{used}" / "findings.md"
    if not findings.exists():
        print(f"round {used} has no findings.md yet: save the critic's reply to {findings}", file=sys.stderr)
        return 1
    text = findings.read_text(encoding="utf-8")
    if kind == "promo" and not table(text, "Side by side"):
        print("the side-by-side table is empty: the critic compares the render with its reference, moment by moment, and fills it in")
        return 1
    judged = next((e for e in records.read(project_of(root), "critic-verdict") if e["round"] == used), None)
    if judged and judged["findings"] != sha256(findings):
        print(f"round {used} has its verdict, {judged['verdict']}, and findings.md was changed after it. The next round judges the next render.", file=sys.stderr)
        return 1
    open_list = blockers(text, kind)
    word = "SHIP" if not open_list else "ONE MORE PASS" if len(rounds) < state["cap"] else "STOP: CAP REACHED"
    for row in state["rounds"]:
        if row["round"] == used:
            row.update(verdict=word, blockers=open_list)
    if not judged:
        records.add(project_of(root), "critic-verdict", round=used, sha256=rounds[-1]["sha256"], verdict=word, blockers=open_list, findings=sha256(findings))
    print("\n".join([word, *(f"- {b}" for b in open_list)]))
    return int(bool(open_list))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path, help="the project's qa/critic folder")
    parser.add_argument("--render", type=Path, help="the render this round reviews")
    parser.add_argument("--kind", choices=KINDS, default="explainer", help="promo: any piece meant to impress (showreel, trailer, showcase)")
    parser.add_argument("--reference", type=Path, action="append", default=[], help="a video the render has to stand next to")
    parser.add_argument("--cap", type=int, help="round cap for this film (1 to 3; more takes --owner-quote)")
    parser.add_argument("--stop-at", help="the owner's stop time, local, ISO 8601 (for example 2026-11-28T21:00)")
    parser.add_argument("--owner-quote", help="the owner's own words asking for more than 3 rounds on this film")
    parser.add_argument("--status", action="store_true", help="print the state")
    parser.add_argument("--verdict", action="store_true", help="compute the last round's verdict from its findings.md")
    args = parser.parse_args()

    root: Path = args.root
    root.mkdir(parents=True, exist_ok=True)
    state_path = root / "rounds.json"
    state = read_json(state_path) or {"cap": HARD_CAP, "stop_at": None, "owner_quote": None, "rounds": []}
    save = lambda: state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    if args.owner_quote:
        state["owner_quote"] = args.owner_quote
    if args.cap is not None:
        if args.cap < 1 or (args.cap > HARD_CAP and not state.get("owner_quote")):
            print(f"A film gets 1 to {HARD_CAP} rounds. For more, pass --owner-quote with the owner's own words for this film.", file=sys.stderr)
            return 1
        state["cap"] = args.cap
    if args.stop_at:
        new_stop, old = datetime.fromisoformat(args.stop_at), state.get("stop_at")
        if old and new_stop > datetime.fromisoformat(old):
            print(f"The stop time is {old}; it moves earlier, never later.", file=sys.stderr)
            return 1
        state["stop_at"] = new_stop.isoformat(timespec="minutes")

    used, cap, now = len(opened(root)), state["cap"], datetime.now()
    if args.status:
        save()
        print(json.dumps({"cap": cap, "rounds_used": used, "stop_at": state.get("stop_at"), "now": now.isoformat(timespec="minutes")}))
        return 0
    if args.verdict:
        code = verdict(root, state)
        save()
        return code
    if state.get("stop_at") and now >= datetime.fromisoformat(state["stop_at"]):
        save()
        print(f"STOP: the stop time {state['stop_at']} has passed. Deliver the kept master with the open list.", file=sys.stderr)
        return 1
    if used >= cap:
        save()
        print(f"CAP REACHED: {used} of {cap} rounds are used. Deliver the kept master with the open list.", file=sys.stderr)
        return 1
    if not args.render or not args.render.is_file():
        parser.error(f"name the render: --render FILE{f' ({args.render} is not a file)' if args.render else ''}")
    lost = [str(r) for r in args.reference if not r.is_file()]
    if lost or (args.kind == "promo" and not args.reference):
        print(f"No reference video at {', '.join(lost)}." if lost else
              "A promo is judged beside a video it wants to stand next to: name one with --reference FILE (reference-to-style measures one).", file=sys.stderr)
        return 1
    if not passed_report(root, args.render):
        return 1

    number = existing_rounds(root) + 1
    folder = root / f"round-{number}"
    folder.mkdir()
    compare(folder, args.render, args.reference)
    inputs = {"render": str(args.render.resolve()), "sha256": sha256(args.render), "kind": args.kind, "references": [str(r.resolve()) for r in args.reference]}
    (folder / "inputs.json").write_text(json.dumps(inputs, indent=2) + "\n", encoding="utf-8")
    pack(folder, root, args.kind)
    records.add(project_of(root), "critic-open", round=number, **inputs)
    state["rounds"].append({"round": number, "opened": now.isoformat(timespec="minutes"), "last": used + 1 == cap})
    save()
    print(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
