#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Say whether this copy of editbay is the newest one, and what to run when it is old.

Usage: version_check.py [--published VERSION|URL]

Compares this copy's plugin.json with the published one (main of the repository it names) and with every other copy on
this machine: the plugin cache, the marketplaces folder, Codex's skills folder, and the folders in EDITBAY_CHECKOUTS or
"checkouts" in ~/.config/editbay/config.json. Exit 0: this is the newest. Exit 1: prints the update command, the newest
copy to use right now as $EB, and the skills it adds.

Why: installed copies stayed at 1.0.1 for weeks after 1.1.0 was out, so every session worked without the three skills
it added. An update reaches a session only when a new one starts.
"""
import argparse, json, os, re, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def manifest(root):
    try:
        m = json.loads((Path(root) / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        return m if m.get("name") == "editbay" else None
    except (OSError, ValueError):
        return None


def number(version):
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def skills(root):
    return {p.parent.name for p in Path(root).glob("skills/*/SKILL.md")}


def published(source, repository):
    if source and re.fullmatch(r"v?\d+(\.\d+)*", source):
        return source.lstrip("v")
    url = source or repository.replace("github.com", "raw.githubusercontent.com").removesuffix(".git") + "/main/.claude-plugin/plugin.json"
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            return json.load(r)["version"]
    except (OSError, ValueError, KeyError) as e:
        print(f"published version: no answer from {url} ({type(e).__name__}); comparing with the copies on this machine")
        return None


def copies(checkouts=None):
    """{folder: manifest} of the other editbay copies here; checkouts: the config's list, read from the file when not given."""
    home = Path.home()
    found = [*home.glob(".claude/plugins/cache/*/editbay/*"), *home.glob(".claude/plugins/marketplaces/*"), home / ".codex/skills/editbay"]
    found += [Path(p).expanduser() for p in os.environ.get("EDITBAY_CHECKOUTS", "").split(os.pathsep) if p]
    if checkouts is None:
        try:
            config = Path(os.environ.get("EDITBAY_CONFIG", home / ".config/editbay/config.json")).expanduser()
            checkouts = json.loads(config.read_text(encoding="utf-8")).get("checkouts")
        except (OSError, ValueError):
            pass
    found += [Path(p).expanduser() for p in checkouts or []]
    return {p.resolve(): m for p in found if (m := manifest(p)) and p.resolve() != ROOT}


def newest_of(versions):
    """The folder with the highest version of {folder: version}; between equals, the one with more skills."""
    return max(versions, key=lambda p: (number(versions[p]), len(skills(p))), default=None)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--published")
    a = ap.parse_args()
    mine = manifest(ROOT)
    if not mine:
        sys.exit(f"{ROOT}: no editbay plugin.json here; run the tool from a full editbay copy")
    here, out = mine["version"], published(a.published, mine.get("repository", ""))
    rest = {p: m["version"] for p, m in copies().items()}
    best = newest_of(rest)
    newest = max([here, *filter(None, [out]), *rest.values()], key=number)
    if number(newest) <= number(here):
        print(f"editbay {here} ({len(skills(ROOT))} skills) is the newest copy: {ROOT.as_posix()}")
        return 0
    print(f"editbay {here} ({len(skills(ROOT))} skills) at {ROOT.as_posix()} is behind {newest}")
    parts = ROOT.parts
    if (ROOT / ".git").exists():
        print(f"update:  git -C {ROOT.as_posix()} pull --ff-only")
    elif "cache" in parts and "plugins" in parts:
        market = parts[parts.index("cache") + 1]
        print(f"update:  claude plugin marketplace update {market} && claude plugin update editbay@{market}, then start a new session")
    else:
        print(f"update:  git clone --depth 1 {mine.get('repository')} and copy it over {ROOT.as_posix()}")
    if best and number(rest[best]) > number(here):
        print(f"use now: EB={best.as_posix()}   ({rest[best]}; read its skills/video-director/SKILL.md)")
        if added := sorted(skills(best) - skills(ROOT)):
            print("adds:    " + ", ".join(added))
    return 1


if __name__ == "__main__":
    sys.exit(main())
