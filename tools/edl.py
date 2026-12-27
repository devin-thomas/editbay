#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""One reader for every cut list, the fingerprint that tells a stale plan from a current one, and the cut lock.

Import:  import edl
  edl.load(path, source=None)   an EDL (cut_plan.py), a selects file, or a hand-made list of source ranges, as one shape:
                                {"fps"?, "source": abs path, "keep": [{"in", "out", "source": abs path, ...} | {"gap": s}]}
                                Hand-made: [[12.0, 15.5], [40.2, 44.0]] or [{"in", "out", "label"?, "source"?}, ...].
  edl.stale(path, data)         what changed since the plan was made (a transcript edited, a source replaced), as messages
  edl.replan_command(path)      the command that plans again with the same options and decisions
  edl.write_lock(path, by)      cut/LOCK.json {edl_sha256, accepted_by, accepted_at, cut_sha256}
  edl.check_lock(path)          None when the EDL is the locked one, else the message to print before exiting 1
CLI:     edl.py --check-lock cut/       exit 0 when cut/edl.json is the locked cut, else 1 with the reason and the fix

Sources are stored relative to the EDL's folder, so a plan can be committed and moved. Standard library only: anything
built on the cut (beat sheet, captions, the scaffold, the report) can check the lock in one line.
"""
import datetime, hashlib, json, os, sys

from media_probe import ffprobe

TOOLS = os.path.dirname(os.path.abspath(__file__))


def tool_command(name, *args):
    """A command line to print: quoted where a path needs it."""
    parts = ["uv", "run", os.path.join(TOOLS, name).replace("\\", "/"), *map(str, args)]
    return " ".join(f'"{p}"' if any(c in p for c in " &()'") else p for p in parts)


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def resolve(path, base):
    return path if os.path.isabs(path) else os.path.normpath(os.path.join(base, path))


def edl_path(path):
    return os.path.join(path, "edl.json") if os.path.isdir(path) else path


def load(path, source=None):
    path = edl_path(path)
    base = os.path.dirname(os.path.abspath(path))
    d = read_json(path)
    if isinstance(d, list):
        d = {"keep": d}
    items = d["keep"] if "keep" in d else d.get("selects") or d.get("segments")
    if items is None:
        raise SystemExit(f"{path}: no \"keep\", \"selects\" or list of ranges in this file")
    main = os.path.abspath(source) if source else resolve(d["source"], base) if d.get("source") else None
    keep = []
    for n, k in enumerate(items):
        k = {"in": k[0], "out": k[1], **({"label": k[2]} if len(k) > 2 else {})} if isinstance(k, (list, tuple)) else dict(k)
        if "gap" not in k:
            k["in"], k["out"] = float(k["in"]), float(k["out"])
            if k["out"] <= k["in"]:
                raise SystemExit(f"{path}: range {n} ends before it starts ({k['in']}-{k['out']})")
            k["source"] = resolve(k["source"], base) if k.get("source") else main
            if not k["source"]:
                raise SystemExit(f"{path}: this file names no source; pass --source")
        keep.append(k)
    return {**d, "source": main or next((k["source"] for k in keep if "source" in k), None), "keep": keep}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def media_print(path):
    """Size and length: enough to notice a replaced or re-encoded source without hashing hours of video."""
    d = ffprobe(path) or {}
    return {"bytes": os.path.getsize(path), "seconds": round(float(d.get("format", {}).get("duration") or 0), 3)}


def stale(path, data):
    """Messages naming each file that changed since the plan. A plan without a fingerprint (hand-made) has none."""
    base, out = os.path.dirname(os.path.abspath(edl_path(path))), []
    made = data.get("made_from") or {}
    for t in made.get("transcripts", []):
        p = resolve(t["path"], base)
        if os.path.exists(p) and sha256(p) != t["sha256"]:
            out.append(f"{p} changed after the plan was made")
    for s in made.get("sources", []):
        p = resolve(s["path"], base)
        if not os.path.exists(p):
            out.append(f"{p} is not there")
            continue
        now = media_print(p)
        if now["bytes"] != s["bytes"] or abs(now["seconds"] - s["seconds"]) > 0.001:
            out.append(f"{p} is a different file from the one planned ({now['seconds']} s, {now['bytes']} bytes; "
                       f"planned on {s['seconds']} s, {s['bytes']} bytes)")
    return out


def replan_command(path):
    return tool_command("cut_plan.py", "--replan", edl_path(path).replace("\\", "/"))


def lock_path(path):
    return os.path.join(os.path.dirname(os.path.abspath(edl_path(path))), "LOCK.json")


def write_lock(path, by, cut):
    path = edl_path(path)
    lock = {"edl_sha256": sha256(path), "accepted_by": by,
            "accepted_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "cut_sha256": sha256(cut)}
    with open(lock_path(path), "w", encoding="utf-8") as f:
        json.dump(lock, f, indent=1)
    return lock


def check_lock(path):
    """None when this EDL is the locked cut, else what is wrong and the command that settles it."""
    path = edl_path(path)
    lp, fix = lock_path(path), tool_command("cut_plan.py", "--lock", path.replace("\\", "/"), "--by", "NAME")
    if not os.path.exists(lp):
        return f"{path} has no lock ({lp}). Accept the cut first: {fix}"
    lock = read_json(lp)
    if lock.get("edl_sha256") != sha256(path):
        return (f"{path} changed after it was locked by {lock.get('accepted_by')} at {lock.get('accepted_at')} ({lp}). "
                f"Rebuild on the new cut, then lock it: {fix}")
    return None


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--check-lock":
        sys.exit(__doc__)
    message = check_lock(sys.argv[2])
    print(message or f"{edl_path(sys.argv[2])} is the locked cut")
    sys.exit(1 if message else 0)
