#!/usr/bin/env python3
"""Validate the editbay plugin without dependencies.

Checks: SKILL.md frontmatter (name == folder, description present), entry points under 500 lines, a Codex
interface file per skill, plugin.json lists exactly the skill folders, every `tools/*.py` a skill names exists,
tools run ffmpeg through tools/ffpin.py and make the folder of what they write, JSON files parse, local Markdown links resolve, and no Markdown leaks a
personal home path.
Exit 0 = pass, 1 = findings.
"""
from pathlib import Path
import ast
import json
import re
import sys
from urllib.parse import unquote, urlsplit

root = Path(__file__).resolve().parents[1]
errors, warnings = [], []
skills = sorted(root.glob("skills/*/SKILL.md"))

for entry in skills:
    rel = entry.relative_to(root)
    text = entry.read_text(encoding="utf-8")
    m = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    if not m:
        errors.append(f"{rel}: missing frontmatter"); continue
    fields = m.group(1)
    if not re.search(rf"^name: {re.escape(entry.parent.name)}$", fields, re.M):
        errors.append(f"{rel}: folder/name mismatch")
    if not re.search(r"^description: .+", fields, re.M):
        errors.append(f"{rel}: missing description")
    if entry.parent.name.startswith("style-") and not re.search(r"^Status: (accepted|changes asked|proof to send)\b.{15,}", text, re.M):
        errors.append(f"{rel}: no Status line; send a 10-15 s proof piece and write the creator's verdict")
    lines = len(text.splitlines())
    if lines >= 500:
        errors.append(f"{rel}: {lines} lines; entry point needs progressive disclosure")
    elif lines > 200:
        warnings.append(f"{rel}: {lines} lines; consider moving detail into references/")
    yaml = entry.parent / "agents" / "openai.yaml"
    if not yaml.exists():
        errors.append(f"{rel}: missing agents/openai.yaml (Codex interface)")
    else:
        y = yaml.read_text(encoding="utf-8")
        for key in ("display_name:", "short_description:", "default_prompt:"):
            if key not in y:
                errors.append(f"{yaml.relative_to(root)}: missing {key}")
        # Codex lists skills installed with the editbay tree as editbay:<skill>, so prompts mention that name.
        if f"$editbay:{entry.parent.name}" not in y:
            errors.append(f"{yaml.relative_to(root)}: default_prompt should mention $editbay:{entry.parent.name}")
    for tool in set(re.findall(r"tools/([\w\-]+\.py)", text)):
        if not (root / "tools" / tool).exists():
            errors.append(f"{rel}: names tools/{tool}, which does not exist")
    for script in set(re.findall(r"(?<![\w/])scripts/([\w\-]+\.(?:py|mjs|ps1|sh))", text)):
        if not (entry.parent / "scripts" / script).exists() and not (root / "scripts" / script).exists():
            errors.append(f"{rel}: names scripts/{script}, which does not exist")

# One pinned ffmpeg (tools/ffpin.py): a bare "ffmpeg" runs whatever PATH offers, and a plain zsh once offered 6.0.
for tool in sorted(root.glob("tools/*.py")):
    if tool.name != "ffpin.py" and re.search(r"""\[\s*["'](ffmpeg|ffprobe)["']""", tool.read_text(encoding="utf-8")):
        errors.append(f"{tool.relative_to(root)}: runs a bare ffmpeg/ffprobe; use `from ffpin import FFMPEG, FFPROBE`")

# Windows: text without an encoding is cp1252 there ("café" became "cafÃ©"), python3 and npx are not executables it can
# start, and os.killpg does not exist.
def text_calls_without_encoding(source):
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or {None, "encoding"} & {k.arg for k in node.keywords}:
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name == "open" and isinstance(func, ast.Name):
            mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
            if mode is None or (isinstance(mode, ast.Constant) and "b" not in str(mode.value)):
                yield node.lineno, "open()"
        elif (name == "read_text" and not node.args) or (name == "write_text" and len(node.args) < 2):
            yield node.lineno, f"{name}()"
        elif name in ("run", "Popen", "check_output") and any(
                k.arg == "text" and getattr(k.value, "value", None) is True for k in node.keywords):
            yield node.lineno, f"{name}(text=True)"


python_files = [p for folder in ("tools", "scripts", "tests", "publication", "skills") for p in sorted((root / folder).rglob("*.py"))]
for script in python_files:
    source = script.read_text(encoding="utf-8")
    for line, call in text_calls_without_encoding(source):
        errors.append(f"{script.relative_to(root)}:{line}: {call} needs encoding=\"utf-8\"")
    if script.parent.name == "tools":
        for pattern, fix in ((r"""\[\s*["']python3["']""", "sys.executable"), (r"""\[\s*["']npx["']""", 'shutil.which("npx") or "npx"')):
            if re.search(pattern, source):
                errors.append(f"{script.relative_to(root)}: starts a program Windows cannot find; use {fix}")

# A tool that writes a file makes its folder (tools/output_path.py): text_check.py --json qa/text.json once ended in a traceback
# because qa/ was not there. Two tools run where their siblings are not (copied to a GPU host, inside Blender) and make it themselves.
OUTPUT_OPTIONS = {"--json", "--out", "--md", "--sheet", "--fcpxml", "--shown-out", "--hits", "--swatch", "--csv", "--normalize"}
MAKE_THEIR_OWN = {"transcribe_faster_whisper.py", "glass_logo.py"}
for tool in sorted(root.glob("tools/*.py")):
    for node in ast.walk(ast.parse(tool.read_text(encoding="utf-8"))) if tool.name not in MAKE_THEIR_OWN else ():
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument":
            named = OUTPUT_OPTIONS & {a.value for a in node.args if isinstance(a, ast.Constant)}
            how = {k.arg: getattr(k.value, "id", "") for k in node.keywords}
            if named and "action" not in how and how.get("type") != "output_path":
                errors.append(f"{tool.relative_to(root)}:{node.lineno}: {min(named)} writes a file; give it type=output_path (tools/output_path.py)")

plugin = root / ".claude-plugin" / "plugin.json"
if plugin.exists():
    listed = {Path(p).name for p in json.loads(plugin.read_text(encoding="utf-8")).get("skills", [])}
    folders = {e.parent.name for e in skills}
    for missing in sorted(folders - listed):
        errors.append(f"plugin.json: skill folder {missing} not listed")
    for extra in sorted(listed - folders):
        errors.append(f"plugin.json: lists {extra}, which has no SKILL.md")
else:
    errors.append(".claude-plugin/plugin.json missing")

for doc in sorted(root.rglob("*.json")):
    if any(p in doc.parts for p in (".git", "node_modules")):
        continue
    try:
        json.loads(doc.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        errors.append(f"{doc.relative_to(root)}: invalid JSON ({e})")

for doc in sorted(root.rglob("*.md")):
    if any(p in doc.parts for p in (".git", "node_modules")):
        continue
    text = doc.read_text(encoding="utf-8")
    if re.search(r"^(<{7}|>{7}|\|{7}) ", text, re.M):
        errors.append(f"{doc.relative_to(root)}: unresolved merge conflict")
    if re.search(r"/Users/[^/\s]+/|/home/[^/\s]+/|C:\\\\Users\\\\[^\\\\\s]+\\\\", text):
        errors.append(f"{doc.relative_to(root)}: machine-specific home path")
    for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
        parsed = urlsplit(target.strip("<>"))
        if parsed.scheme or not parsed.path:
            continue
        candidates = [doc.parent / unquote(parsed.path)]
        overrides = root / "publication" / "public"
        if overrides in doc.parents:
            # an override replaces the file at the same path in the public export, so its links resolve from there
            candidates.append(root / doc.parent.relative_to(overrides) / unquote(parsed.path))
        if not any(c.exists() for c in candidates):
            errors.append(f"{doc.relative_to(root)}: missing link {target}")

for lock in [*root.glob("skills/**/uv.lock"), *root.glob("tools/**/uv.lock")]:
    for place in sorted(set(re.findall(r'registry = "(?!https://)([^"]+)"', lock.read_text(encoding="utf-8")))):
        errors.append(f"{lock.relative_to(root)}: packages come from {place}, a folder on one machine; run uv lock without UV_FIND_LINKS")

for w in warnings:
    print("warn:", w, file=sys.stderr)
for e in errors:
    print(e, file=sys.stderr)
if errors:
    sys.exit(1)
sys.stdout.reconfigure(encoding="utf-8")
print(f"PASS: {len(skills)} skills; frontmatter, Codex interfaces, plugin list, tools, pinned ffmpeg, JSON, links, home paths")
