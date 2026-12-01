#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Open the next film-critic round, or refuse when the bounds are used up (film-critic skill).

    uv run critic_gate.py QA_CRITIC_DIR [--cap N] [--stop-at "2026-11-28T21:00"] [--owner-quote TEXT]
    uv run critic_gate.py QA_CRITIC_DIR --status

Creates QA_CRITIC_DIR/round-N/ and records it in QA_CRITIC_DIR/rounds.json. Prints the folder
and exits 0. Exits 1, creating nothing, when the round cap is used or the stop time has passed.

The cap is 3. --cap may lower it. A cap above 3 is accepted only with --owner-quote, the
owner's own words for this film, which are stored in rounds.json. The stop time is local time
and, once written, can only be made earlier.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

HARD_CAP = 3


def load(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"cap": HARD_CAP, "stop_at": None, "owner_quote": None, "rounds": []}


def existing_rounds(root: Path) -> int:
    numbers = [int(m.group(1)) for p in root.glob("round-*") if p.is_dir() and (m := re.fullmatch(r"round-(\d+)", p.name))]
    return max(numbers, default=0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path, help="the project's qa/critic folder")
    parser.add_argument("--cap", type=int, help="round cap for this film (1 to 3; above 3 needs --owner-quote)")
    parser.add_argument("--stop-at", help="the owner's stop time, local, ISO 8601 (for example 2026-11-28T21:00)")
    parser.add_argument("--owner-quote", help="the owner's own words allowing a cap above 3 for this film")
    parser.add_argument("--status", action="store_true", help="print the state and exit without opening a round")
    args = parser.parse_args()

    root: Path = args.root
    root.mkdir(parents=True, exist_ok=True)
    state_path = root / "rounds.json"
    state = load(state_path)

    if args.cap is not None:
        if args.cap < 1:
            print("REFUSED: the cap must be at least 1.", file=sys.stderr)
            return 1
        if args.cap > HARD_CAP and not (args.owner_quote or state.get("owner_quote")):
            print(f"REFUSED: a cap above {HARD_CAP} needs --owner-quote with the owner's own words for this film.", file=sys.stderr)
            return 1
        state["cap"] = args.cap
    if args.owner_quote:
        state["owner_quote"] = args.owner_quote
    if args.stop_at:
        new_stop = datetime.fromisoformat(args.stop_at)
        old = state.get("stop_at")
        if old and new_stop > datetime.fromisoformat(old):
            print(f"REFUSED: the stop time is {old}; it can be made earlier, not later.", file=sys.stderr)
            return 1
        state["stop_at"] = new_stop.isoformat(timespec="minutes")

    used = max(existing_rounds(root), len(state["rounds"]))
    cap = state["cap"]
    now = datetime.now()

    if args.status:
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"cap": cap, "rounds_used": used, "stop_at": state.get("stop_at"), "now": now.isoformat(timespec="minutes")}))
        return 0

    if state.get("stop_at") and now >= datetime.fromisoformat(state["stop_at"]):
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        print(f"STOP: the stop time {state['stop_at']} has passed. Deliver the kept master with the open list.", file=sys.stderr)
        return 1
    if used >= cap:
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        print(f"CAP REACHED: {used} of {cap} rounds are used. Deliver the kept master with the open list.", file=sys.stderr)
        return 1

    number = used + 1
    folder = root / f"round-{number}"
    folder.mkdir()
    state["rounds"].append({"round": number, "opened": now.isoformat(timespec="minutes"), "last": number == cap})
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
