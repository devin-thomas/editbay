#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""What a finished project still holds that editbay should have: scripts, and lessons nobody applied.

Usage:
  retro_scan.py PROJECT [PROJECT ...] [--editbay DIR]
  retro_scan.py PROJECT --save                                keep everything listed on this machine, and write ISSUE.md
  retro_scan.py PROJECT --branch NAME --worktree DIR          for editbay's maintainers: a branch with the scripts in it
Lists
  scripts   .py .sh .ps1 .mjs .js .ts in the project that editbay does not have, with line counts and the closest
            editbay tool (compositions, dependencies and build output are not looked at)
  lessons   rows of RETRO*.md and PLAYBOOK*.md tables with an "owner" column whose "applied" cell is empty
  inbox     learning/inbox/*.md files for editbay that still say "status: new"
--save puts each lesson into LESSONS.md beside your editbay config (~/.config/editbay/), which `edit_brief.py start` prints
at the start of every later video, copies the scripts to the scripts/ folder there, writes where it went into the row's
"applied" cell or the inbox file's status, and writes PROJECT/ISSUE.md: the same lessons as one issue text for editbay's
issue page. After it the scan exits 0.
--branch opens that branch of the editbay checkout in a new worktree and copies the scripts into its tools/, ready to
be made general, tested and committed. A row with owner "project only" stays with the project, and so does a script
that such a row names. Exit 1 while anything is listed; 0 when the project holds nothing editbay lacks.
"""
import argparse, json, math, os, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = (".py", ".sh", ".ps1", ".mjs", ".js", ".ts")
SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "hf", "dist", "build", "vendor", "media", "renders"}


def read(path):
    return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def walk(root):
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for name in files:
            yield Path(folder) / name


def tokens(path, text):
    return {t.lower() for t in re.findall(r"[A-Za-z_]{4,}", text)} | {t for t in re.split(r"[_\-.]+", path.stem.lower()) if t}


def inventory(editbay):
    found = [p for p in walk(editbay) if p.suffix in SCRIPTS and p.relative_to(editbay).parts[0] in ("tools", "scripts", "skills")]
    return {p.relative_to(editbay).as_posix(): read(p) for p in found}


def tables(path):
    """Rows of every Markdown table that has an owner column, as {header: cell}."""
    header = None
    for line in read(path).splitlines():
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
        elif "owner" in header and not all(re.fullmatch(r":?-+:?", c) for c in cells):
            yield dict(zip(header, cells))


def own_folder():
    """Where this machine keeps its editbay settings: beside the config file."""
    return Path(os.path.expanduser(os.environ.get("EDITBAY_CONFIG") or "~/.config/editbay/config.json")).resolve().parent


def mark(path, saved):
    """Write where each unapplied lesson went into its row."""
    lines, header, rows = read(path).splitlines(), None, []
    for n, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            if "owner" in header and "applied" not in header:   # the column this fills
                header.append("applied")
                lines[n], lines[n + 1] = line.rstrip() + " applied |", lines[n + 1].rstrip() + "---|"
            continue
        row = dict(zip(header, cells))
        if row.get("owner") and "project only" not in row["owner"].lower() and not row.get("applied") and not all(re.fullmatch(r":?-+:?", c) for c in cells):
            cells += [""] * (len(header) - len(cells))
            cells[header.index("applied")] = saved
            lines[n] = "| " + " | ".join(cells) + " |"
            rows.append(row)
    if rows:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return rows


def save(project, editbay, scripts, inbox):
    """Everything the scan listed, kept where the next video reads it, and one issue text."""
    project, own = Path(project).resolve(), own_folder()
    own.mkdir(parents=True, exist_ok=True)
    rows = [r for path in sorted(walk(project)) if path.suffix == ".md" and path.name.upper().startswith(("RETRO", "PLAYBOOK"))
            for r in mark(path, "LESSONS.md, ISSUE.md")]
    for name in inbox:
        path = project / name
        text = re.sub(r"^status:\s*new\s*$", "status: applied LESSONS.md", read(path), flags=re.M)
        path.write_text(text, encoding="utf-8", newline="\n")
        said = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
        rows.append({"owner": "editbay", "lesson": " ".join(said.split()), "evidence": name})
    kept = []
    for script in scripts:
        dst = own / "scripts" / script["path"].name
        n = 1
        while dst.exists() and read(dst) != read(script["path"]):
            n += 1
            dst = dst.with_name(f"{script['path'].stem}-{n}{script['path'].suffix}")
        dst.parent.mkdir(exist_ok=True)
        dst.write_bytes(script["path"].read_bytes())
        kept.append((script, dst))
    lessons = own / "LESSONS.md"
    before = read(lessons) if lessons.is_file() else "# Lessons from finished videos\n\n"
    lines = [f"- {r.get('owner')}: {r.get('lesson', '')}" + (f" ({r['change']})" if r.get("change") else "") for r in rows]
    lines += [f"- script {dst.as_posix()}: made for one video by hand; " + (f"closest editbay tool {s['closest']}" if s["closest"] else "editbay has nothing like it")
              for s, dst in kept]
    added = [line for line in lines if line not in before.splitlines()]
    lessons.write_text(before + "".join(line + "\n" for line in added), encoding="utf-8", newline="\n")
    version = json.loads(read(ROOT / ".claude-plugin" / "plugin.json"))
    issue = project / "ISSUE.md"
    body = [f"# {len(rows)} lesson{'s' * (len(rows) != 1)} from a finished video", "", f"editbay {version['version']}", ""]
    for r in rows:
        body += [f"## {r.get('lesson') or r.get('change')}", "", f"- Skill or tool: {r.get('owner')}", f"- What happened: {r.get('evidence', '')}"]
        body += ([f"- Change that helped: {r['change']}"] if r.get("change") else []) + [""]
    for s, _ in kept:
        body += [f"## Script {s['path'].name}", "", f"- {s['lines']} lines, written by hand for this video; {describe(s).split(', ', 1)[1]}", ""]
    issue.write_text("\n".join(body), encoding="utf-8", newline="\n")
    print(f"saved {len(added)} lines in {lessons}; edit_brief.py start prints them for the next video")
    print(f"wrote {issue}: take out what is private, then file it at {version['repository']}/issues/new, or run: "
          f"gh issue create --repo {'/'.join(version['repository'].split('/')[-2:])} --title \"{body[0][2:]}\" --body-file \"{issue}\"")


def scan(project, editbay=ROOT):
    """(scripts, lessons, inbox) for one project."""
    project, editbay = Path(project).resolve(), Path(editbay).resolve()
    lessons, kept, inbox = [], "", []
    for path in walk(project):
        where = path.relative_to(project).as_posix()
        if path.suffix == ".md" and path.name.upper().startswith(("RETRO", "PLAYBOOK")):
            for row in tables(path):
                if "project only" in row["owner"].lower():
                    kept += " " + " ".join(row.values())
                elif row.get("owner") and not row.get("applied"):
                    lessons.append(f"{where} row {row.get('#', '?')} ({row['owner']}): {row.get('lesson', '')}")
        elif path.suffix == ".md" and path.parent.name == "inbox" and path.parent.parent.name == "learning":
            head = read(path)[:600]
            if re.search(r"^status:\s*new\s*$", head, re.M) and "editbay" in head:
                inbox.append(where)
    have = inventory(editbay)
    mine_already = {read(p) for p in (own_folder() / "scripts").glob("*") if p.is_file()}
    mine = {name: tokens(Path(name), text) for name, text in have.items()}
    rarity = {}
    for words in mine.values():
        for word in words:
            rarity[word] = rarity.get(word, 0) + 1
    weight = lambda word: math.log((len(mine) + 1) / (rarity.get(word, 0) + 0.5))
    scripts = []
    if project == editbay:
        return scripts, lessons, inbox
    for path in walk(project):
        if path.suffix not in SCRIPTS or path.is_relative_to(editbay) or path.name in kept:
            continue
        text = read(path)
        if text in have.values() or text in mine_already:
            continue
        words = tokens(path, text)
        total = sum(map(weight, words)) or 1
        score, closest = max(((sum(map(weight, words & other)) / total, name) for name, other in mine.items()),
                             default=(0, ""))
        scripts.append({"path": path, "where": path.relative_to(project).as_posix(), "lines": len(text.splitlines()),
                        "closest": closest if score > 0.15 else ""})
    return sorted(scripts, key=lambda s: s["where"]), sorted(lessons), sorted(inbox)


def describe(script):
    near = f"closest {script['closest']}" if script["closest"] else "nothing close"
    return f"{script['where']}  {script['lines']} lines, {near}"


def open_branch(editbay, branch, worktree, scripts):
    git = lambda *args: subprocess.run(["git", "-C", str(editbay), *args], capture_output=True, text=True,
                                       encoding="utf-8", errors="replace")
    if git("rev-parse", "--git-dir").returncode:
        raise SystemExit(f"retro_scan: {editbay} is not a git checkout; clone editbay and pass --editbay")
    exists = git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0
    r = git("worktree", "add", str(worktree), branch) if exists else git("worktree", "add", "-b", branch, str(worktree))
    if r.returncode:
        raise SystemExit(f"retro_scan: {r.stderr.strip()}")
    target = Path(worktree) / "tools"
    target.mkdir(exist_ok=True)
    for script in scripts:
        dst = target / script["path"].name
        n = 1
        while dst.exists():
            dst = target / f"{script['path'].stem}_from_project{n}{script['path'].suffix}"
            n += 1
        dst.write_bytes(script["path"].read_bytes())
        print(f"copied {script['where']} to {dst}")
    print(f"branch {branch} is open at {Path(worktree).resolve()}: make each script general, test it, run "
          f"scripts/validate.py, then commit")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("projects", nargs="+"); ap.add_argument("--editbay", default=str(ROOT))
    ap.add_argument("--save", action="store_true"); ap.add_argument("--branch"); ap.add_argument("--worktree")
    a = ap.parse_args()
    if bool(a.branch) != bool(a.worktree):
        ap.error("--branch and --worktree go together")
    everything, listed = [], 0
    for project in a.projects:
        scripts, lessons, inbox = scan(project, a.editbay)
        everything += scripts
        for title, rows in (("Scripts editbay does not have", [describe(s) for s in scripts]),
                            ("Lessons not applied", lessons), ("Inbox files still new", inbox)):
            if rows:
                print(f"{title} ({project}):\n  " + "\n  ".join(rows))
                listed += len(rows)
        if a.save and (scripts or lessons or inbox):
            save(project, a.editbay, scripts, inbox)
            listed = 0
    if a.branch and everything:
        open_branch(Path(a.editbay).resolve(), a.branch, a.worktree, everything)
    elif a.branch:
        print("no scripts to move; no branch opened")
    if not listed:
        print("nothing left in the project that editbay lacks")
    return 1 if listed else 0


if __name__ == "__main__":
    sys.exit(main())
