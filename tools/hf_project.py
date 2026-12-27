"""Read a HyperFrames project: its files, frame rate, cues, content hash, and editbay's own rules. Used by hf.py."""
import functools
import hashlib
import json
import os
import re
from html.parser import HTMLParser
from urllib.parse import unquote

VALUE_FLAGS = {"-o", "--output", "-c", "--composition", "-f", "--fps", "-q", "--quality", "-w", "--workers", "--format", "--resolution",
               "--crf", "--start", "--end", "--video-bitrate", "--variables", "--variables-file", "--at", "--range", "--frames",
               "--out", "--output-dir", "--frames-cache-dir", "--describe", "--batch", "--prores-profile", "--skill"}
LEFT_OUT = {"node_modules", ".git", ".hyperframes", ".thumbnails", "renders", "snapshots"}  # unless a page names a file in them
MEDIA_TAGS = {"img", "video", "audio", "source", "script", "iframe", "embed", "track", "input"}


def option_value(args, *names):
    for i, value in enumerate(args):
        if value in names and i + 1 < len(args):
            return args[i + 1]
        for name in names:
            if name.startswith("--") and value.startswith(name + "="):
                return value.split("=", 1)[1]
    return None


def project_dir(args):
    """The project named in a CLI command, else the current directory."""
    for before, value in zip([""] + args[1:], args[1:]):
        if before not in VALUE_FLAGS and not value.startswith("-") and os.path.isfile(os.path.join(value, "index.html")):
            return os.path.abspath(value)
    return os.getcwd()


def index_of(project):
    """The index.html of a project folder, or the page itself; without one, how to build it."""
    index = os.path.join(project, "index.html") if not str(project).endswith((".html", ".htm")) else str(project)
    if not os.path.isfile(index):
        scaffold = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hf_scaffold.py")
        raise SystemExit(f"no composition at {index}. Name the folder that holds it, or build it: uv run {scaffold} "
                         f"--beats beats/beats.resolved.json --brand BRAND.json --out {project}")
    return index


def take_flag(args, name, value=True):
    """(args without the flag, its value or None)."""
    kept, found, i = [], None, 0
    while i < len(args):
        if args[i] == name:
            if value and i + 1 >= len(args):
                raise SystemExit(f"hf.py: {name} needs a value")
            found = args[i + 1] if value else True
            i += 2 if value else 1
        elif value and args[i].startswith(name + "="):
            found = args[i].split("=", 1)[1]
            i += 1
        else:
            kept.append(args[i])
            i += 1
    return kept, found


def without_project(args, project):
    """args without the project folder, wherever it stands."""
    kept = [args[0]]
    for before, value in zip([""] + args[1:], args[1:]):
        if before in VALUE_FLAGS or value.startswith("-") or not os.path.isdir(value) or os.path.abspath(value) != project:
            kept.append(value)
    return kept


def read(path):
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


def composition_fps(doc):
    m = re.search(r'data-composition-id=[^>]*?data-fps=["\']([0-9.]+)|data-fps=["\']([0-9.]+)[^>]*?data-composition-id', doc)
    return float(next(g for g in m.groups() if g)) if m else None


class Page(HTMLParser):
    """The files one HTML page names, the pages it mounts, and its timed elements."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.refs, self.mounts, self.timed, self.root, self.css, self.inside, self.imports = [], [], {}, {}, "", None, ""
        self.feed(text)
        self.close()
        self.refs += css_refs(self.css)
        try:
            table = json.loads(self.imports or "{}")
            self.refs += [v for v in table.get("imports", {}).values() if v.startswith((".", "/")) and not v.endswith("/")]
        except (ValueError, AttributeError):
            pass

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        self.inside = "importmap" if tag == "script" and a.get("type") == "importmap" else tag if tag in ("style", "script") else None
        if tag in MEDIA_TAGS and a.get("src"):
            self.refs.append(a["src"])
        if tag == "link" and a.get("href") and not re.search(r"preconnect|dns-prefetch|canonical|alternate", a.get("rel", "")):
            self.refs.append(a["href"])
        if tag in ("image", "use"):
            self.refs.append(a.get("href") or a.get("xlink:href") or "")
        self.refs += [a["poster"]] if a.get("poster") else []
        self.refs += [part.split()[0] for part in a.get("srcset", "").split(",") if part.strip() and not part.strip().startswith("data:")]
        self.refs += css_refs(a.get("style", ""))
        for key, value in a.items():
            if key.startswith("data-") and value.startswith("{"):
                self.refs += re.findall(r'"src"\s*:\s*"([^"]+)"', value)
        if a.get("data-composition-src"):
            self.mounts.append(a["data-composition-src"])
        if a.get("data-composition-id") and not self.root:
            self.root = a
        try:
            if a.get("id"):
                self.timed[a["id"]] = (float(a["data-start"]), float(a["data-start"]) + float(a["data-duration"]))
        except (KeyError, ValueError):
            pass

    def handle_endtag(self, tag):
        self.inside = None

    def handle_data(self, data):
        if self.inside == "style":
            self.css += data
        elif self.inside == "importmap":
            self.imports += data


def css_refs(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found = [m[1] or m[2] or m[3] for m in re.finditer(r"url\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)\"']*))\s*\)", css)]
    return [u.strip() for u in found if u] + re.findall(r"@import\s+[\"']([^\"']+)[\"']", css)


def spelled_the_same(path, parts):
    """False when one of the last `parts` names of path has other capitals on disk: a case-sensitive host won't find it."""
    path = os.path.normpath(path)
    for _ in range(parts):
        path, name = os.path.split(path)
        if name not in os.listdir(path or "."):
            return False
    return True


def referenced_files(project, start="index.html"):
    """(files the composition names, [(page, reference, problem)]) for the start page and every page it mounts."""
    files, faults, seen = set(), [], set()

    def follow(path, as_css=False):
        real = os.path.normcase(os.path.abspath(path))
        if real in seen:
            return
        seen.add(real)
        rel = os.path.relpath(path, project).replace(os.sep, "/")
        page = None if as_css else Page(read(path))
        for ref in css_refs(read(path)) if as_css else page.refs + page.mounts:
            if not ref or ref.startswith(("#", "//")) or re.match(r"[a-zA-Z][a-zA-Z0-9+.-]+:", ref) or "{{" in ref or "${" in ref:
                continue
            clean = unquote(re.split(r"[?#]", ref, maxsplit=1)[0])
            if not clean:
                continue
            tries = ([os.path.join(project, clean.lstrip("/"))] if clean.startswith("/") else
                     [os.path.join(os.path.dirname(path), clean), os.path.join(project, clean)])
            hit = next((t for t in tries if os.path.isfile(t)), None)
            if not hit:
                faults.append((rel, ref, "no such file"))
                continue
            if not spelled_the_same(hit, sum(part not in ("", ".", "..") for part in clean.split("/")) if ".." not in clean else 1):
                faults.append((rel, ref, "the file's name has other capitals, which a case-sensitive render host won't find"))
            files.add(os.path.normpath(os.path.abspath(hit)))
            if clean.lower().endswith(".css"):
                follow(hit, as_css=True)
            elif page and ref in page.mounts or clean.lower().endswith((".html", ".htm")):
                follow(hit)
    if os.path.isfile(os.path.join(project, start)):
        follow(os.path.join(project, start))
    else:
        faults.append((start, start, "no such file"))
    return files, faults


def within(path, folder):
    """True when path is inside folder."""
    path, folder = (os.path.normcase(os.path.abspath(p)) for p in (path, folder))
    return path.startswith(folder + os.sep)


def project_files(project, output=None):
    """Every file that can change the picture or sound: the project's own, and the ones its pages name anywhere else."""
    keep, walked = set(), set()
    for folder, dirs, names in os.walk(project, followlinks=True):
        real = os.path.realpath(folder)
        dirs[:] = [] if real in walked else [d for d in dirs if d not in LEFT_OUT]
        walked.add(real)
        rendered = {n[:-len(".render.json")] for n in names if n.endswith(".render.json")}
        keep |= {os.path.normpath(os.path.join(os.path.abspath(folder), n)) for n in names
                 if n not in rendered and not n.endswith((".render.json", ".md", ".log")) and n != ".DS_Store" and ".previous." not in n}
    keep |= referenced_files(project)[0]
    return sorted(keep - {os.path.normpath(os.path.abspath(output))} if output else keep)


def file_hash(path):
    info = os.stat(path)
    return _file_hash(path, info.st_size, info.st_mtime_ns)


@functools.lru_cache(maxsize=None)
def _file_hash(path, _size, _changed):  # one command asks for the same footage more than once
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def output_hash(path):
    """sha256 of a rendered file, or of a folder's file names and contents (png-sequence, hls)."""
    if not os.path.isdir(path):
        return file_hash(path)
    return tree_hash({os.path.relpath(os.path.join(d, n), path).replace(os.sep, "/"): file_hash(os.path.join(d, n))
                      for d, _, names in os.walk(path) for n in names})


def tree_hash(hashes):
    return hashlib.sha256("\n".join(f"{name}\t{digest}" for name, digest in sorted(hashes.items())).encode()).hexdigest()


def manifest(project, output=None):
    """{path relative to the project, with forward slashes: sha256}."""
    return {os.path.relpath(p, project).replace(os.sep, "/"): file_hash(p) for p in project_files(project, output)}


def project_hash(project, output=None):
    return tree_hash(manifest(project, output))


def timing(project, args=()):
    """(duration in seconds or None, fps) of the project as these render arguments will produce it."""
    index = os.path.join(project, "index.html")
    root = Page(read(index)).root if os.path.isfile(index) else {}
    rate = option_value(list(args), "--fps", "-f") or root.get("data-fps") or "30"
    top, _, bottom = rate.partition("/")
    try:
        duration = float(root["data-duration"])
    except (KeyError, ValueError):
        duration = None
    return duration, float(top) / float(bottom or 1)


def seconds(text):
    """Seconds from 77.9 or 1:17.9."""
    total = 0.0
    for part in str(text).split(":"):
        total = total * 60 + float(part)
    return total


def cue_window(project, cue_ids, pad=0.5, beats=None):
    """(start, end) that covers these cues with pad seconds on both sides. The built page wins over the beat sheet,
    because it is what renders."""
    index = os.path.join(project, "index.html")
    spans = Page(read(index)).timed if os.path.isfile(index) else {}
    up = os.path.dirname(os.path.abspath(project))
    sheets = [beats] if beats else [os.path.join(d, n) for d in (os.path.join(up, "beats"), up, project)
                                    for n in ("beats.resolved.json", "beats.json")]
    sheet = next((s for s in sheets if os.path.isfile(s)), None)
    planned = {}
    if sheet:
        with open(sheet, encoding="utf-8") as f:
            planned = {c["id"]: (float(c["start"]), float(c["end"])) for c in json.load(f).get("cues", []) if {"id", "start", "end"} <= c.keys()}
    unknown = [c for c in cue_ids if c not in spans and c not in planned]
    if unknown:
        raise SystemExit(f"hf.py: no cue {', '.join(unknown)} in {index}" + (f" or {sheet}" if sheet else "")
                         + f". Cues: {', '.join(planned or spans) or 'none'}")
    found = [spans.get(c) or planned[c] for c in cue_ids]
    return min(s for s, _ in found) - pad, max(e for _, e in found) + pad


def calls(script, names):
    """(receiver, method, [top-level arguments]) of each `x.method(...)` call in a script, for the methods named."""
    for m in re.finditer(r"([\w$\])]+)\s*\.\s*(" + "|".join(names) + r")\s*\(", script):
        depth, quote, args, begin, i = 0, None, [], m.end(), m.end()
        while i < len(script):
            ch = script[i]
            if quote:
                if ch == "\\":
                    i += 1
                elif ch == quote:
                    quote = None
            elif ch in "\"'`":
                quote = ch
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    args.append(script[begin:i].strip())
                    break
                depth -= 1
            elif ch == "," and depth == 0:
                args.append(script[begin:i].strip())
                begin = i + 1
            i += 1
        yield m[1], m[2], args


POSITION = {"to": 2, "from": 2, "set": 2, "fromTo": 3, "add": 1, "addLabel": 1, "call": 2}  # argument index of a timeline position


def editbay_lint(project, check_stderr=""):
    """editbay's own rules (listed in hf.py), on the project's HTML files and the check's stderr for font mapping."""
    findings = []

    def error(code, file, message):
        findings.append({"severity": "error", "code": code, "file": file, "message": message})
    pages = [os.path.join(d, f) for d, _, fs in os.walk(project) if "node_modules" not in d for f in fs if f.endswith(".html")]
    index = os.path.join(project, "index.html")
    root_fps = composition_fps(read(index)) if os.path.isfile(index) else None
    for page in sorted(pages):
        doc = read(page)
        rel = os.path.relpath(page, project)
        fps = composition_fps(doc) or root_fps  # sub-compositions render on the root's grid
        if fps:
            off = []
            for tag in re.finditer(r"<(\w+)\b[^>]*\bdata-start=[\"']([0-9.]+)[\"'][^>]*>", doc):
                start = float(tag.group(2))
                d = re.search(r"\bdata-duration=[\"']([0-9.]+)[\"']", tag.group(0))
                for what, t in (("start", start), ("end", start + float(d.group(1)) if d else None)):
                    if t is not None and abs(t * fps - round(t * fps)) > 0.001:
                        ident = re.search(r'\bid=["\']([^"\']+)', tag.group(0))
                        off.append(f"<{tag.group(1)}{' #' + ident.group(1) if ident else ''}> {what} {t:g} "
                                   f"(frame {t * fps:.3f}; write {round(t * fps) / fps:.6f})")
            if off:
                error("frame-grid", rel, f"{len(off)} clip edge(s) off the {fps:g} fps grid, e.g. " + "; ".join(off[:4]))
        for script in re.findall(r"<script\b(?![^>]*\bsrc=)[^>]*>(.*?)</script>", doc, re.S):
            hits = sorted(set(re.sub(r"[\"'`]", "", m.group(0)).strip() for m in re.finditer(
                r"\bautoAlpha\s*:|\bvisibility\s*:\s*[\"'`]?\w+|\.style\.visibility\s*=", script)))
            if hits:
                error("seek-visibility", rel, f"timeline script toggles visibility ({', '.join(hits[:3])}); hide with opacity "
                      "fromTo pairs: visibility toggles vanish after backward seeks under the runtime")
            early = [f".{method}(…, {args[POSITION[method]]})" for receiver, method, args in calls(script, POSITION)
                     if receiver != "gsap" and len(args) > POSITION[method] and re.fullmatch(r"-\s*[\d.]+", args[POSITION[method]])]
            if early:
                error("negative-position", rel, f"{', '.join(early[:3])} starts before 0, and GSAP moves every other tween later to "
                      "make room, so the whole composition is late; start it at 0 and set its phase in the from values")
    for page, ref, problem in referenced_files(project)[1]:
        error("missing-asset", page, f"{ref}: {problem}")
    for fam in sorted(set(re.findall(r"No deterministic font mapping for: ([^\n]+)", check_stderr))):
        error("font-mapping", "(compiler)", f"no deterministic font mapping for {fam.strip()}: the render machine picks the face; "
              "use a mapped family (JetBrains Mono, Inter, ...) or a local @font-face")
    return {"ok": not findings, "errorCount": len(findings), "warningCount": 0, "findings": findings}
