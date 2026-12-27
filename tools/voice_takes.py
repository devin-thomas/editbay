#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "soundfile", "soxr", "uppercut-ffmpeg-loudness", "uppercut-revisioned-file", "uppercut-speech-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-speech-text%401.0.0/uppercut_speech_text-1.0.0-py3-none-any.whl"]
# ///
"""Pick the take of each sentence. The newest take is not the best one: in one episode a re-roll was worse than the first
try, and in another 33 of 164 passages used a later attempt.

Usage:  voice_takes.py select narration/
Order: fewest real word differences, then no clipping, silence, cut-off end or odd pitch, then the pace nearest the
target (150 wpm, or `target_wpm` in the voice's limits), then the earlier take. Only takes that voiceover_check.py has
checked and that match the current script and voice are compared.

Writes selection.json {sentence id: {i, take, reason, flags, candidates: [{take, real_words, flags, wpm}]}}, and joins
narration.wav again when a choice changed. The table it prints is the narration's result: exit 0 means every sentence has
a take with the right words, a pace inside the limits and no signal fault; exit 1 prints the command that gets there.
"""
import argparse, os, sys

from voiceover import read_json, rejoin, takes_of, write_json
from voiceover_check import LIMITS


def rank(check, target):
    faults = [f for f in check["flags"] if "LU" not in f and "wpm" not in f]  # the join corrects level, the next key is pace
    return check["real_words"], len(faults), abs(check.get("wpm", 0) - target)


def reason(best, others, target):
    if not others:
        return "the only take"
    runner = min(others, key=lambda c: rank(c, target))
    mine, theirs = rank(best, target), rank(runner, target)
    if mine[0] != theirs[0]:
        return f"{mine[0]} wrong words against {theirs[0]}"
    if mine[1] != theirs[1]:
        return f"no {', '.join(runner['flags'])}" if not mine[1] else f"{mine[1]} faults against {theirs[1]}"
    return f"{best['wpm']} wpm is nearest {target}" if mine[2] != theirs[2] else "the earlier of two equals"


def select(folder):
    narration = read_json(os.path.join(folder, "narration.json"))
    target = {**LIMITS, **(narration.get("limits") or {})}["target_wpm"]
    selection, unchecked, faulty = {}, [], []
    for s in narration["sentences"]:
        checks = {n: t["check"] for n, t in takes_of(folder, s["id"]).items()
                  if t["request_sha256"] == s["request_sha256"] and t.get("check")}
        if s["take"] not in checks:
            unchecked.append(s["i"])
            continue
        take = min(checks, key=lambda n: (*rank(checks[n], target), n))
        best = checks[take]
        flags = [f for f in best["flags"] if "LU" not in f]
        why = reason(best, [c for n, c in checks.items() if n != take], target)
        selection[s["id"]] = {"i": s["i"], "take": take, "reason": why, "flags": best["flags"], "candidates": [
            {"take": n, **{k: c.get(k) for k in ("real_words", "flags", "wpm")}} for n, c in checks.items()]}
        print(f"[{s['i']:03d}] take {take:02d} of {len(checks)}  {best['real_words']} wrong words  {best.get('wpm', 0):3} wpm  {why}"
              + (f"  ({'; '.join(flags)})" if flags else ""))
        if best["real_words"] or flags:
            faulty.append(s["i"])
    if unchecked:
        print(f"\nsentence(s) {', '.join(map(str, unchecked))} hold a take without a check. Transcribe {os.path.join(folder, 'narration.wav')}, then: "
              f"voiceover_check.py {os.path.join(folder, 'narration.json')} TRANSCRIPT.json")
        return 1
    write_json(os.path.join(folder, "selection.json"), selection)
    changed = {s["id"]: selection[s["id"]]["take"] for s in narration["sentences"] if selection[s["id"]]["take"] != s["take"]}
    if changed:
        rejoin(folder, changed)
        print(f"\nnarration.wav joined again with {len(changed)} other take(s). Transcribe it once more and run voiceover_check.py for the new word times.")
    if faulty:
        print(f"\n{len(faulty)} sentence(s) still carry a fault. Another take: voiceover.py SCRIPT --out {folder} --redo {','.join(map(str, faulty))}\n"
              "After two re-rolls rewrite the sentence; a voice that reads faster by nature gets its own `limits` in the config.")
        return 1
    print(f"\nall {len(selection)} sentences have a clean take")
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("select").add_argument("narration")
    return select(ap.parse_args().narration.rstrip("/\\"))


if __name__ == "__main__":
    sys.exit(main())
