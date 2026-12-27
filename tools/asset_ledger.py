#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Provenance for every asset an edit uses, and a gate that fails when something on screen has none.

Usage:
  asset_ledger.py add assets/ledger.json FILE --kind capture|official|stock|generated|own --source URL_OR_NOTE
                  [--license "..."] [--label "on-screen label"] [--prompt "..."] [--tool "..."] [--cost-usd 0.12]
                  [--source-file SOURCE] [--source-start SECONDS --source-end SECONDS]
                  [--name RELATIVE_ASSET_PATH]
  asset_ledger.py check assets/ledger.json --composition hf/ [--ignore 'brand/shell/snippets/**']
                                                               (every src/href under hf/ that points at a file has an entry;
                                                               generated and stock entries carry a licence; generated
                                                               entries carry an on-screen label or where they are credited; nested
                                                               url() references inside data: URLs are ignored)
  asset_ledger.py add assets/ledger.json PLATE --kind derived --command "..." --input PATH [--input PATH ...]
                  [--tool-version blender=4.2]                  how a matte, plate or render was made; python and
                                                               ffmpeg versions are recorded by themselves
  asset_ledger.py rebuild assets/ledger.json NAME              run that command again and compare the bytes, so a
                                                               deleted or cleaned-up derived asset comes back
  asset_ledger.py list assets/ledger.json
Paths in a derived entry are relative to the project folder (the folder above assets/), where the command runs.
Kinds: capture (our own screenshot or recording of something), official (a brand's own logo or press asset), stock
(licensed library media), generated (made by a model: label it), own (made for this project: renders, synthesis),
derived (computed from other files by a command; check fails one without its command and inputs).
Exit 1 when check finds a gap.
"""
import argparse, datetime, fnmatch, hashlib, json, os, platform, re, subprocess, sys

KINDS = ("capture", "official", "stock", "generated", "own", "derived")


def load(path):
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"assets": []}


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def project_of(ledger):
    return os.path.dirname(os.path.dirname(os.path.abspath(ledger)))


def versions(command, given):
    found = {"python": platform.python_version()}
    if "ffmpeg" in command.lower():
        from ffpin import VERSION, label
        found.update(ffmpeg=label(VERSION))
    for spec in given:
        name, _, version = spec.partition("=")
        if not name or not version:
            raise SystemExit("asset_ledger: --tool-version must be NAME=VERSION")
        found[name] = version
    return found


def rebuild(ledger, led, name):
    root = project_of(ledger)
    entry = next((e for e in led["assets"] if e["kind"] == "derived" and name in (e["file"], os.path.basename(e["file"]))), None)
    if not entry:
        raise SystemExit(f"asset_ledger: no derived asset called {name!r} in {ledger}")
    changed = []
    for item in entry["inputs"]:
        path = os.path.join(root, item["file"])
        if not os.path.isfile(path):
            changed.append(f"{item['file']} is missing")
        elif sha(path) != item["sha256"]:
            changed.append(f"{item['file']} changed since {entry['added']}")
    for line in changed:
        print("FAIL", line)
    if changed:
        return 1
    r = subprocess.run(entry["command"], shell=True, cwd=root)
    out = os.path.join(root, entry["path"])
    if r.returncode or not os.path.isfile(out):
        print(f"FAIL {entry['file']}: the command exited {r.returncode}: {entry['command']}")
        return 1
    if sha(out) != entry["sha256"]:
        print(f"FAIL {entry['file']}: rebuilt with different bytes; recorded with {entry['tool_versions']}")
        return 1
    print(f"rebuilt {entry['path']}: same bytes")
    return 0


def css_url_refs(text):
    """Read CSS url() values while treating a nested SVG data URL as one opaque reference."""
    refs, i = [], 0
    while True:
        start = text.find("url(", i)
        if start < 0:
            return refs
        j, depth, quote = start + 4, 1, None
        value = []
        while j < len(text) and depth:
            ch = text[j]
            if quote:
                value.append(ch)
                if ch == quote and (j == 0 or text[j - 1] != "\\"):
                    quote = None
            elif ch in "'\"":
                quote = ch; value.append(ch)
            elif ch == "(":
                depth += 1; value.append(ch)
            elif ch == ")":
                depth -= 1
                if depth:
                    value.append(ch)
            else:
                value.append(ch)
            j += 1
        refs.append("".join(value).strip().strip("'\""))
        i = max(j, start + 4)


def references(text):
    refs = re.findall(r"\b(?:src|href)\s*=\s*[\"']([^\"']+)[\"']", text, re.I)
    return refs + css_url_refs(text)


def ledger_key(value):
    """Normalize a composition-relative asset path, with legacy basename compatibility."""
    value = str(value).replace("\\", "/").lstrip("./")
    if value.startswith("assets/"):
        value = value[7:]
    return value


def asset_name(value):
    value = str(value).replace("\\", "/")
    if not value or value.startswith("/") or any(part in ("", ".", "..") for part in value.split("/")):
        raise SystemExit("asset_ledger: --name must be a non-empty relative path without . or .. components")
    return value


def ignored(path, composition, patterns):
    if not patterns:
        return False
    rel = os.path.relpath(path, composition).replace(os.sep, "/")
    return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(os.path.basename(rel), p) for p in patterns)


def content_gaps(used, entry, composition):
    """The file on screen is the one that was looked at, and a product shot names how and from what it was captured."""
    out = []
    path = next((p for p in (os.path.join(composition, used), os.path.join(composition, "assets", used))
                 if os.path.isfile(p)), None)
    again = f"add it again (asset_ledger.py add ... --name {entry['file']}"
    if path and entry.get("sha256") and sha(path) != entry["sha256"]:
        out.append(f"{used}: the file changed since it was described; look at it, then {again} --shows ...)")
    if entry.get("kind") in ("capture", "stock") and not entry.get("shows"):
        out.append(f"{used}: nothing records what is visible in it; look at its sheet, then {again} --shows ...)")
    if entry.get("product_shot") and not (entry.get("script") and entry.get("build")):
        out.append(f"{used}: product shot without its capture script and build; {again} --script ... --build ...)")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ad = sub.add_parser("add"); ad.add_argument("ledger"); ad.add_argument("file")
    ad.add_argument("--kind", choices=KINDS, required=True); ad.add_argument("--source", default="")
    ad.add_argument("--command", dest="made_by", default=""); ad.add_argument("--input", action="append", default=[])
    ad.add_argument("--tool-version", action="append", default=[])
    ad.add_argument("--license", default=""); ad.add_argument("--label", default=""); ad.add_argument("--prompt", default="")
    ad.add_argument("--tool", default=""); ad.add_argument("--cost-usd", type=float, default=0.0); ad.add_argument("--note", default="")
    ad.add_argument("--name", help="unique path relative to the composition's assets/ directory")
    ad.add_argument("--source-file", default="", help="source recording for a clip segment")
    ad.add_argument("--source-start", type=float); ad.add_argument("--source-end", type=float)
    ad.add_argument("--shows", default="", help="what is visible in it, written after looking")
    ad.add_argument("--product-shot", action="store_true", help="footage that shows the product working")
    ad.add_argument("--script", default="", help="the capture script of a product shot")
    ad.add_argument("--build", default="", help="the commit or release a product shot was captured from")
    ck = sub.add_parser("check"); ck.add_argument("ledger"); ck.add_argument("--composition", required=True)
    ck.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                    help="ignore an unused composition file or directory (relative glob; repeatable)")
    ls = sub.add_parser("list"); ls.add_argument("ledger")
    rb = sub.add_parser("rebuild"); rb.add_argument("ledger"); rb.add_argument("name")
    a = ap.parse_args()
    led = load(a.ledger)
    if a.cmd == "rebuild":
        sys.exit(rebuild(a.ledger, led, a.name))
    if a.cmd == "add":
        if a.kind == "derived" and not (a.made_by and a.input):
            raise SystemExit("asset_ledger: a derived asset needs --command and at least one --input")
        if a.kind != "derived" and not a.source:
            raise SystemExit("asset_ledger: --source is required")
        if (a.source_start is None) != (a.source_end is None):
            raise SystemExit("asset_ledger: --source-start and --source-end must be supplied together")
        if a.source_file and a.source_start is None:
            raise SystemExit("asset_ledger: --source-file requires --source-start and --source-end")
        if a.source_start is not None and not a.source_file:
            raise SystemExit("asset_ledger: --source-file is required for a source segment")
        if a.source_start is not None and a.source_start >= a.source_end:
            raise SystemExit("asset_ledger: source segment end must be after its start")
        digest = sha(a.file)
        entry = {"file": asset_name(a.name or os.path.basename(a.file)), "sha256": digest, "sha256_16": digest[:16], "kind": a.kind, "source": a.source, "license": a.license,
                 "label": a.label, "prompt": a.prompt, "tool": a.tool, "cost_usd": a.cost_usd, "note": a.note,
                 "added": datetime.date.today().isoformat()}
        entry.update({k: v for k, v in (("shows", a.shows), ("product_shot", a.product_shot), ("script", a.script),
                                        ("build", a.build)) if v})
        if a.kind == "derived":
            root = project_of(a.ledger)
            relative = lambda path: os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")
            entry.update(source=a.source or a.made_by, command=a.made_by, path=relative(a.file),
                         inputs=[{"file": relative(i), "sha256": sha(i)} for i in a.input],
                         tool_versions=versions(a.made_by, a.tool_version))
        if a.source_file:
            entry["source_file"] = a.source_file
        if a.source_start is not None:
            entry["source_start"] = a.source_start
            entry["source_end"] = a.source_end
        prior = next((e for e in led["assets"] if e.get("file") == entry["file"]), None)
        if prior and not a.name and prior.get("sha256") != digest:
            raise SystemExit(
                f"asset_ledger: basename collision for {entry['file']!r}; use --name with a unique relative path"
            )
        led["assets"] = [e for e in led["assets"] if e["file"] != entry["file"]] + [entry]
        os.makedirs(os.path.dirname(os.path.abspath(a.ledger)), exist_ok=True)
        json.dump(led, open(a.ledger, "w", encoding="utf-8"), indent=1)
        print(f"recorded {entry['file']} ({a.kind})")
    elif a.cmd == "list":
        for e in led["assets"]:
            print(f"{e['kind']:9} {e['file']:40} {e['license'] or '-':22} {e['source']}")
        print(f"{len(led['assets'])} assets; generation spend ${sum(e.get('cost_usd', 0) for e in led['assets']):.2f}")
    else:
        known = {}
        duplicate_keys = set()
        for entry in led["assets"]:
            key = ledger_key(entry.get("file", ""))
            if key in known:
                duplicate_keys.add(key)
            known[key] = entry
        used, gaps = set(), []
        ignored_files = 0
        for root, dirs, files in os.walk(a.composition):
            if "node_modules" in root:
                continue
            kept_dirs = []
            for directory in dirs:
                if ignored(os.path.join(root, directory), a.composition, a.ignore):
                    ignored_files += 1
                else:
                    kept_dirs.append(directory)
            dirs[:] = kept_dirs
            for f in files:
                path = os.path.join(root, f)
                if ignored(path, a.composition, a.ignore):
                    ignored_files += 1
                    continue
                if f.endswith((".html", ".css")):
                    text = open(path, encoding="utf-8", errors="ignore").read()
                    for ref in references(text):
                        if ref and not ref.startswith(("http", "data:", "//", "#")) and not ref.endswith((".html", ".css")):
                            used.add(ledger_key(ref))
        for entry in led["assets"]:
            if entry.get("kind") == "derived":
                if not entry.get("command"):
                    gaps.append(f"{entry.get('file')}: derived asset without the command that made it")
                if not entry.get("inputs"):
                    gaps.append(f"{entry.get('file')}: derived asset without its inputs")
        for key in sorted(duplicate_keys):
            gaps.append(f"{key}: duplicate ledger path")
        for u in sorted(used):
            e = known.get(u)
            if not e and "/" not in u:
                matches = [entry for key, entry in known.items() if os.path.basename(key) == os.path.basename(u)]
                if len(matches) == 1:
                    e = matches[0]
                elif len(matches) > 1:
                    gaps.append(f"{u}: ambiguous basename; add ledger entries with unique --name paths")
                    continue
            if not e:
                gaps.append(f"{u}: used in the composition, not in the ledger")
            elif e["kind"] in ("stock", "generated", "official") and not e["license"]:
                gaps.append(f"{u}: {e['kind']} asset without a licence or terms note")
            elif e["kind"] == "generated" and not (e["label"] or e["note"]):
                gaps.append(f"{u}: generated asset: add --label with its on-screen words, or --note with where the video credits it")
            if e:
                gaps += content_gaps(u, e, a.composition)
        segments = []
        for entry in led["assets"]:
            if not entry.get("source_file") or entry.get("source_start") is None or entry.get("source_end") is None:
                continue
            try:
                start, end = float(entry["source_start"]), float(entry["source_end"])
            except (TypeError, ValueError):
                gaps.append(f"{entry.get('file', '?')}: source segment times must be numeric")
                continue
            if start >= end:
                gaps.append(f"{entry.get('file', '?')}: source segment end must be after start")
                continue
            segments.append((entry["source_file"], start, end, entry.get("file", "?")))
        for i, (source, start, end, file) in enumerate(segments):
            for other_source, other_start, other_end, other_file in segments[i + 1:]:
                if source != other_source or start >= other_end or other_start >= end:
                    continue
                relation = "duplicate source segment" if start == other_start and end == other_end else "overlapping source segments"
                gaps.append(f"{file} and {other_file}: {relation} in {source} ({max(start, other_start):g}-{min(end, other_end):g}s)")
        for g in gaps:
            print("GAP", g)
        print(f"{len(used)} assets used; {len(gaps)} gaps; {ignored_files} ignored composition path(s)")
        sys.exit(1 if gaps else 0)


if __name__ == "__main__":
    main()
