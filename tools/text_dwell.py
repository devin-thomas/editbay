#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""How long each text is up, how long it needs, and the times that give it: the arithmetic behind text_check.py --dwell.

No browser here. judge(samples, duration) turns the page's samples into findings and the moves that clear them;
write(...) puts those moves into the composition: the clip's data-start and data-duration, and a small script at the end
of the page that shifts the tweens bringing the text in and out, so a scene keeps its own animation code.
"""
import json, math, os, re
from html.parser import HTMLParser

import beats_check
from text_page import STEP

PASS_MIN = 0.2    # a move across a text for less than this is a cut's own motion
LEAD = 1.0        # a text may come in this much earlier than planned
JOINED_MAX = 50   # characters of two captions joined into one
SECONDS_PER_WORD, MIN_TEXT, FLASH_HOLD = beats_check.SECONDS_PER_WORD, beats_check.MIN_TEXT, beats_check.FLASH_HOLD

RETIME = r"""<script id="editbay-retime">
      /* Written by text_check.py --fix: each entry shifts the tweens that bring one element in or out. */
      (function () {
        const moves = %s;
        const tl = window.__timelines[%s];
        for (const m of moves) {
          const el = document.querySelector(m.el), clip = el && (el.closest("[data-start]") || el), plan = [];
          for (const tween of el ? tl.getChildren(true, true, false) : []) {
            if (!tween.targets().some((x) => x === el || el.contains(x) || (x.contains(el) && clip.contains(x)))) continue;
            const s = tween.startTime(), e = s + tween.duration(), middle = m.from ? (m.from[0] + m.from[1]) / 2 : 0;
            if (m.pass !== undefined) { if (s <= m.pass && e >= m.pass) plan.push([tween, s + m.by]); }
            else if (s >= middle && s <= m.from[1] + 0.35) plan.push([tween, s + m.to[1] - m.from[1]]);
            else if (s < middle && e >= m.from[0] - 0.35 && s >= m.from[0] - 1.2) plan.push([tween, s + m.to[0] - m.from[0]]);
          }
          for (const [tween, at] of plan) tween.startTime(Math.max(0, at));
        }
      })();
    </script>"""


def reading_time(share, need, step=STEP):
    """Seconds of reading a text gives: the time it is up, but never ahead of the letters that have arrived."""
    read = 0.0
    for s in share:
        read = read + step if s > 0.999 else max(read, min(read + step, s * need))
    return round(read, 3)


def appearances(share, need, lit=None, step=STEP):
    """[{start, end, dwell}] of one text, from the share of it that can be read at each sample. `lit` marks the samples where
    it is drawn at all, so a line that something passes over stays one appearance."""
    lit, out, i = lit or [s > 0 for s in share], [], 0
    while i < len(share):
        if not lit[i]:
            i += 1
            continue
        j = i
        while j < len(share) and lit[j]:
            j += 1
        seen = [k for k in range(i, j) if share[k] > 0]
        if seen:
            first, last = seen[0], seen[-1] + 1
            out.append({"start": round(first * step, 3), "end": round(last * step, 3), "dwell": reading_time(share[first:last], need, step)})
        i = j
    return out


def dwell_needed(text, caption=False, flash=False, code=False):
    words = beats_check.word_count([text])
    if flash and words <= 3:
        return FLASH_HOLD
    return MIN_TEXT if caption or code else max(MIN_TEXT, round(SECONDS_PER_WORD * words, 2))


def plan_spans(items, duration, lead=LEAD):
    """New start and end for texts that share one place, in time order: [{start, end, short}].

    items: {start, end, need} with optional lo and hi, the bounds of the scene the text lives in. A text that is too short
    first holds until the next one, then comes in up to `lead` earlier, then the next one starts later by the time it has to
    spare. "short" is what is still missing."""
    out = [{"start": i["start"], "end": i["end"], "short": 0.0} for i in items]
    for k, item in enumerate(items):
        now, following = out[k], out[k + 1] if k + 1 < len(out) else None
        lo, hi = item.get("lo", 0.0), min(item.get("hi", duration), duration)
        short = item["need"] - (now["end"] - now["start"])
        if short <= 1e-6:
            continue
        hold = min(short, max(0.0, min(hi, following["start"] if following else duration) - now["end"]))
        now["end"], short = now["end"] + hold, short - hold
        first = max(lo, out[k - 1]["end"] if k else 0.0, item["start"] - lead)
        early = min(short, max(0.0, now["start"] - first))
        now["start"], short = now["start"] - early, short - early
        if short > 1e-6 and following and hi > now["end"]:
            spare = max(0.0, following["end"] - following["start"] - items[k + 1]["need"])
            push = min(short, spare, hi - now["end"])
            now["end"], following["start"], short = now["end"] + push, max(following["start"], now["end"] + push), short - push
        now["short"] = short
    return [{key: round(v, 3) if v > 1e-6 else 0.0 for key, v in o.items()} for o in out]


def runs(samples, step=STEP, join=2, least=PASS_MIN):
    """Sample numbers as [start, end] seconds, joining gaps of up to `join` samples; shorter runs than `least` drop out."""
    out = []
    for k in samples:
        if out and k - out[-1][1] <= join:
            out[-1][1] = k
        else:
            out.append([k, k])
    return [[round(a * step, 3), round((b + 1) * step, 3)] for a, b in out if (b + 1 - a) * step >= least - 1e-6]


def clear_crossing(text, crossing):
    """What to change so nothing passes over the text while it is read: ("end" | "start" | "mover", seconds)."""
    if crossing[0] - text["start"] >= text["need"] - 1e-6:
        return "end", crossing[0]
    if text["end"] - crossing[1] >= text["need"] - 1e-6:
        return "start", crossing[1]
    return "mover", round(text["end"] - crossing[0], 3)


def overlap_share(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / small if w > 0 and h > 0 and small > 0 else 0.0


def timed_texts(measured, step=STEP):
    texts = []
    for i, u in enumerate(measured["units"]):
        need = dwell_needed(u["text"], u["caption"], u["flash"], u.get("code"))
        if u.get("code"):  # a listing runs past its panel: a line counts from its first letters
            u = {**u, "share": [1.0 if s > 0 else 0.0 for s in u["share"]]}
        seen = appearances(u["share"], need, u.get("lit"), step)
        if not seen or len(re.findall(r"\w", u["text"])) < 2:  # one letter in a tile is a shape, not a line
            continue
        best = max(seen, key=lambda s: s["dwell"])
        first, last = round(best["start"] / step), round(best["end"] / step)
        around = sorted(range(first, last), key=lambda k: abs(k - (first + last) / 2))
        texts.append({**{k: u[k] for k in ("text", "path", "selector", "caption", "clip")}, "unit": i, **best,
                      "need": need, "clear": max(u["share"][first:last]), "box": next(u["boxes"][k] for k in around if u["boxes"][k]),
                      "ink": next(u["inks"][k] for k in around if u["boxes"][k]), "words": u.get("words") or []})
    return join_counters(texts)


def join_counters(texts):
    """"0 of 6", "1 of 6", ... drawn one after another in one place are one line whose number changes."""
    out, shape = [], lambda t: re.sub(r"\d+", "0", t["text"])
    for t in sorted(texts, key=lambda t: t["start"]):
        same = next((o for o in out if o is not t and re.search(r"\d", t["text"]) and shape(o) == shape(t)
                     and abs(o["end"] - t["start"]) < 0.15 and overlap_share(o["box"], t["box"]) > 0.7), None)
        if same:
            same.update(end=t["end"], dwell=round(same["dwell"] + t["dwell"], 3), text=t["text"])
        else:
            out.append(t)
    return out


def judge(measured, duration, step=STEP):
    """(texts, findings, moves): every timed text, what is wrong, and {unit: new span} that clears it."""
    texts, crowd = timed_texts(measured, step), {}
    for t in texts:
        if t["clip"]:
            crowd[t["clip"]["id"]] = crowd.get(t["clip"]["id"], 0) + 1
    findings, moves = [], {}
    for t in texts:
        if t["dwell"] >= t["need"] - step / 2 - 1e-6:
            continue
        apart = lambda o: min(o["end"], t["end"]) - max(o["start"], t["start"]) < 0.1
        lane = sorted((o for o in texts if o is t or (o["caption"] and t["caption"]) or (
            o["caption"] == t["caption"] and apart(o) and overlap_share(o["box"], t["box"]) > 0.2)), key=lambda o: o["start"])
        items = []
        for o in lane:
            scene = o["clip"] if o["clip"] and crowd[o["clip"]["id"]] > 1 else None
            need = o["need"] + step + (o["end"] - o["start"] - o["dwell"]) if o is t else min(o["need"], o["end"] - o["start"])
            items.append({"start": o["start"], "end": o["end"], "need": need, **({"lo": scene["start"], "hi": scene["end"]} if scene else {})})
        planned = plan_spans(items, duration)
        for o, p in zip(lane, planned):
            if (abs(p["start"] - o["start"]) > 1e-3 or abs(p["end"] - o["end"]) > 1e-3) and o["unit"] not in moves:
                moves[o["unit"]] = {"text": o, "start": p["start"], "end": p["end"]}
        mine = planned[lane.index(t)]
        findings.append({"check": "dwell", "path": t["path"], "text": t["text"], "up": t["dwell"], "need": t["need"], "at": [t["start"], t["end"]],
                         "to": [mine["start"], mine["end"]], "short": mine["short"], "caption": t["caption"], "unit": t["unit"], "clear": t["clear"],
                         "words_that_fit": max(1, math.floor((mine["end"] - mine["start"]) / SECONDS_PER_WORD))})
    for c in measured["crossings"]:
        text = next((t for t in texts if t["unit"] == c["unit"]), None)
        for span in runs(c["at"], step) if text else []:
            if min(span[1], text["end"]) - max(span[0], text["start"]) < PASS_MIN - 1e-6:
                continue  # something that slides in and stays ends the text; it does not pass over it
            planned = moves.get(text["unit"], text)  # clear of the text's new times when those move too
            what, value = clear_crossing({"start": planned["start"], "end": planned["end"], "need": text["need"]}, span)
            findings.append({"check": "crossed", "path": text["path"], "text": text["text"], "by": c["path"], "by_selector": c["selector"],
                             "at": span, "fix": what, "value": value, "unit": text["unit"]})
            if what != "mover" and text["unit"] not in moves:
                moves[text["unit"]] = {"text": text, "start": value if what == "start" else text["start"], "end": value if what == "end" else text["end"]}
    return texts, findings, moves


def describe(f):
    head = f"{f['path']}  \"{f['text'][:60]}\""
    if f["check"] == "crossed":
        fix = {"end": f"end the text at {f['value']:.2f}s", "start": f"start the text at {f['value']:.2f}s",
               "mover": f"start that move {f['value']:.2f}s later, at {f['at'][0] + f['value']:.2f}s"}[f["fix"]]
        return f"{f['by']} moves across it {f['at'][0]:.2f}-{f['at'][1]:.2f}s: {fix}  {head}"
    if f["clear"] < 0.95:
        return (f"at most {f['clear']:.0%} of its letters are ever clear ({f['at'][0]:.2f}-{f['at'][1]:.2f}s): something lies over it or it runs "
                f"past its box; move it, or give it a smaller size  {head}")
    line, to = f"up {f['up']:.2f} s, needs {f['need']:g} s ({f['at'][0]:.2f}-{f['at'][1]:.2f}s)", f"{f['to'][0]:.2f}-{f['to'][1]:.2f}s"
    if f["short"] <= 0:
        return f"{line}: set {to}  {head}"
    more = "join it to the caption beside it" if f["caption"] else f"cut it to {f['words_that_fit']} words"
    return f"{line}: {to} is all the room there is; {more}  {head}"


# ---- writing the times

class Spans(HTMLParser):
    """Where the element with one id starts and ends in the source: .found = (tag, inside, inside end, end)."""
    VOID = {"img", "br", "input", "source", "meta", "link", "hr", "wbr", "track", "col", "area", "base", "embed"}

    def __init__(self, doc, ident):
        super().__init__(convert_charrefs=False)
        self.lines = [0]
        for line in doc.split("\n"):
            self.lines.append(self.lines[-1] + len(line) + 1)
        self.ident, self.depth, self.found, self.open = ident, 0, None, None
        self.feed(doc)

    def at(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        if self.open is None and self.found is None and dict(attrs).get("id") == self.ident:
            self.open, self.depth = (self.at(), self.at() + len(self.get_starttag_text())), 0
            if tag in self.VOID:
                self.found, self.open = (*self.open, self.open[1], self.open[1]), None
        if self.open and tag not in self.VOID:
            self.depth += 1

    def handle_startendtag(self, tag, attrs):
        if tag in self.VOID:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.open and tag not in self.VOID:
            self.depth -= 1
            if self.depth == 0:
                self.found, self.open = (*self.open, self.at(), self.at() + len(tag) + 3), None


def frame_time(t, fps):
    return f"{round(t * fps) / fps:.6f}".rstrip("0").rstrip(".") or "0"


def set_clip(doc, ident, start, end, fps):
    where = Spans(doc, ident).found
    if not where:
        return doc
    tag = doc[where[0]:where[1]]
    length = round(end * fps) / fps - round(start * fps) / fps
    for name, value in (("start", start), ("duration", length)):
        tag = re.sub(rf"(\bdata-{name}=[\"'])[\d.]+", lambda m: m.group(1) + frame_time(value, fps), tag)
    return doc[:where[0]] + tag + doc[where[1]:]


def join_captions(doc, first, second):
    """The second caption's words at the end of the first. Its id stays on a span, so its word tweens still find it."""
    a, b = Spans(doc, first).found, Spans(doc, second).found
    if not a or not b or a[0] > b[0]:
        return doc
    wrap = lambda tag: (re.sub(r'(\bstyle=")', r'\1white-space:normal;', tag, count=1) if 'style="' in tag
                        else tag[:-1] + ' style="white-space:normal">')  # two rows now, where each was set on one
    inner, words = doc[a[1]:a[2]], doc[b[1]:b[2]]
    p, q = re.fullmatch(r"(.*<p\b[^>]*>)(.*)(</p>\s*)", inner, re.S), re.fullmatch(r".*<p\b[^>]*>(.*)</p>\s*", words, re.S)
    joined = (f'{re.sub(r"<p[^>]*>$", lambda m: wrap(m.group(0)), p.group(1))}{p.group(2)} <span id="{second}">{q.group(1)}</span>{p.group(3)}' if p and q
              else f'{inner} <span id="{second}">{words}</span>')
    return doc[:a[0]] + wrap(doc[a[0]:a[1]]) + joined + doc[a[2]:b[0]] + doc[b[3]:]


def add_retiming(doc, moved):
    """The retiming script at the end of the page, added to the moves an earlier run wrote."""
    ident = re.search(r'data-composition-id=["\']([^"\']+)', doc)
    key = json.dumps(ident.group(1) if ident else "main")
    earlier = re.search(r'<script id="editbay-retime">.*?const moves = (\[.*?\]);\n.*?</script>', doc, re.S)
    if earlier:
        return doc.replace(earlier.group(0), RETIME % (json.dumps(json.loads(earlier.group(1)) + moved), key))
    at = doc.rindex("</template>" if "</template>" in doc else "</body>")
    return doc[:at] + RETIME % (json.dumps(moved), key) + "\n  " + doc[at:]


def join_short_captions(texts, findings, source, save, fps):
    """Short captions with no room of their own, written into the neighbour they fit with. Returns (units used, changes)."""
    captions = sorted((t for t in texts if t["caption"] and t["clip"] and t["clip"]["id"]), key=lambda t: t["start"])
    used, changes = set(), []

    def doc_of(t):
        doc = source(t["clip"]["file"] or "index.html")
        where = Spans(doc, t["clip"]["id"]).found
        return doc[where[1]:where[2]] if where else ""

    for f in findings:
        t = next((c for c in captions if c["unit"] == f["unit"]), None)
        if f["check"] != "dwell" or f["short"] <= 0 or not t or t["unit"] in used:
            continue
        k = captions.index(t)
        joined = lambda o: '<span id="cap' in doc_of(o)
        near = [] if joined(t) else [o for o in captions[max(k - 1, 0):k + 2] if o is not t and not joined(o) and o["unit"] not in used and o["clip"]["file"] == t["clip"]["file"]
                and len(o["text"]) + len(t["text"]) < JOINED_MAX]
        if not near:
            continue
        other = min(near, key=lambda o: max(o["start"], t["start"]) - min(o["end"], t["end"]))
        a, b = sorted((other, t), key=lambda o: o["start"])
        name, off = a["clip"]["file"] or "index.html", a["clip"]["offset"]
        doc = join_captions(source(name), a["clip"]["id"], b["clip"]["id"])
        if doc != source(name):
            save(name, set_clip(doc, a["clip"]["id"], a["clip"]["start"] - off, b["clip"]["end"] - off, fps))
            used |= {a["unit"], b["unit"]}
            changes.append(f"joined captions #{a['clip']['id']} and #{b['clip']['id']}: \"{a['text']} {b['text']}\"")
    return used, changes


def moved_clip(t, m):
    """The clip's new bounds: it opens at least as early and closes at least as late as its text, keeping its fades."""
    clip, start, end = t["clip"], t["clip"]["start"], t["clip"]["end"]
    if m["start"] < t["start"]:
        start = min(start, m["start"] - (t["start"] - start if t["start"] - start < 0.7 else 0.0))
    elif m["start"] > t["start"] and t["start"] - start < 0.7:
        start += m["start"] - t["start"]
    if m["end"] > t["end"]:
        end = max(end, m["end"] + (end - t["end"] if end - t["end"] < 0.7 else 0.0))
    elif m["end"] < t["end"] and end - t["end"] < 0.7:
        end += m["end"] - t["end"]
    return max(start, clip["offset"]), end


def write(project, texts, findings, moves, duration, fps, beats=None):
    """Write the new times into the composition, and the holds into the beat sheet. Returns one line per change."""
    files = {}

    def source(name):
        if name not in files:
            with open(os.path.join(project, name), encoding="utf-8") as f:
                files[name] = f.read()
        return files[name]

    used, changes = join_short_captions(texts, findings, source, files.__setitem__, fps)
    tweens, holds = {}, {}
    for unit, m in moves.items():
        t, clip = m["text"], m["text"]["clip"]
        if unit in used or not clip:
            continue
        name, off = clip["file"] or "index.html", clip["offset"]
        if clip["id"] and (t["caption"] or sum(bool(o["clip"]) and o["clip"]["id"] == clip["id"] for o in texts) == 1):
            start, end = moved_clip(t, m)
            end = min(end, duration)
            files[name] = set_clip(source(name), clip["id"], start - off, end - off, fps)
            holds[clip["id"]] = math.ceil((end - start) * 100 - 1e-6) / 100
        tweens.setdefault(name, []).append({"el": t["selector"], "from": [round(t["start"] - off, 3), round(t["end"] - off, 3)],
                                            "to": [round(m["start"] - off, 3), round(m["end"] - off, 3)]})
        changes.append(f"{t['path']}: {t['start']:.2f}-{t['end']:.2f}s -> {m['start']:.2f}-{m['end']:.2f}s")
    for f in findings:
        if f["check"] == "crossed" and f["fix"] == "mover":
            tweens.setdefault("index.html", []).append({"el": f["by_selector"], "pass": round(sum(f["at"]) / 2, 3), "by": f["value"]})
            changes.append(f"{f['by']}: its pass at {f['at'][0]:.2f}s starts {f['value']:.2f}s later, after \"{f['text'][:40]}\"")
    for name, moved in tweens.items():
        files[name] = add_retiming(source(name), moved)
    for name, doc in files.items():
        with open(os.path.join(project, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(doc)
    if beats and holds:
        with open(beats, encoding="utf-8") as f:
            sheet = json.load(f)
        for c in sheet["cues"]:
            if c["id"] in holds:
                c["hold_min"] = max(holds[c["id"]], c.get("hold_min", 0))
                changes.append(f"{os.path.basename(beats)}: {c['id']} hold_min {c['hold_min']:g}")
        with open(beats, "w", encoding="utf-8", newline="\n") as f:
            json.dump(sheet, f, ensure_ascii=False, indent=1)
    return changes
