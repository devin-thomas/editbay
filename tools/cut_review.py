#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = ["numpy", "soundfile", "uppercut-av-align>=1.1.0", "uppercut-caption-groups>=1.1.0"]
# ///
"""A phone-first page of a cut's removals: hear each join and what came out, put it back or keep it out, pick a take.

Usage:
  cut_review.py cut/edl.json [--out cut/review]
  cut_plan.py --replan cut/edl.json --decisions cut/review/decisions.json      applies what the page saved
Writes a folder of plain files (index.html, source and cut sound as .m4a, frame strips, decisions.json) that opens from
disk or from any static host. The page lists what needs a decision, the takes of each repeated line, and every removal
with its words in context. Nothing is chosen in advance, choices are kept on the device as they are made, and Save works
with only some of them made. Save writes decisions.json in place where the host accepts a PUT; anywhere else it hands
the file over (the share sheet on a phone, a download on a computer): put it in the review folder.
decisions.json: {"restore": [ids], "cut": [ids], "takes": {"t1": 2}, "places": {id: {"src", "in", "out"}}}. Places let
cut_plan.py find each one again when the plan has changed since the page was made.
The joins are played from the plan's own sound, sliced as the renderer slices it, so no render is needed first.
"""
import argparse, html, json, os, subprocess, sys, tempfile

import numpy as np
import soundfile as sf

import edl as cutlist
from cut_plan import load_words, mm
from cut_render import SR, count, cut_audio, media
from ffpin import FFMPEG
from output_path import output_path


def ff(*args):
    r = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *map(str, args)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit(f"cut_review: {r.stderr[-600:]}")


def strip(source, start, end, out, tiles=5):
    """Five frames across a range, side by side: enough to see typing, a reaction or a flub."""
    length = max(end - start, 0.2)
    ff("-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", source, "-an", "-vf",
       f"fps={tiles / length:.6f},scale=240:-2,tpad=stop=5:stop_mode=clone,tile={tiles}x1", "-frames:v", 1, "-q:v", 4, out)


def join_times(d):
    """{(source, out, next in): second on the cut} for every place two keeps meet."""
    times, acc = {}, 0
    for a, b in zip(d["keep"], d["keep"][1:]):
        acc += count(a, d["fps"])
        if "gap" not in a and "gap" not in b and a["source"] == b["source"]:
            times[a["source"], round(a["out"], 3), round(b["in"], 3)] = acc / d["fps"]
    return times


def collect(path, d, folder):
    """Everything the page shows, as plain data; writes the media beside it."""
    base = os.path.dirname(os.path.abspath(path))
    made = d["made_from"]
    sources = [cutlist.resolve(s["path"], base) for s in made["sources"]]
    words = [load_words(cutlist.resolve(t["path"], base)) for t in made["transcripts"]]
    pictures = [media(s)["video"] is not None for s in sources]
    number = lambda x: x["src"] if "src" in x else sources.index(cutlist.resolve(x["source"], base)) if x.get("source") else 0
    for n, s in enumerate(sources):
        ff("-i", s, "-vn", "-ac", 1, "-af", "aresample=async=1:first_pts=0", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart",
           os.path.join(folder, f"source{n}.m4a"))
    with tempfile.TemporaryDirectory(prefix="review_") as tmp:
        wav = os.path.join(tmp, "cut.wav")
        sf.write(wav, np.vstack(cut_audio(d["keep"], d["fps"], tmp)), SR, subtype="PCM_16")
        ff("-i", wav, "-ac", 1, "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", os.path.join(folder, "cut.m4a"))
    joins = join_times(d)
    picked = [(x.get("src", 0), x["in"], x["out"]) for x in d.get("selects", []) if "in" in x]
    # A cut made of selects shows what came out inside them, not the rest of the take.
    shown = lambda x: not picked or any(n == number(x) and a <= x["in"] and x["out"] <= b for n, a, b in picked)

    def item(x, removed, why):
        n = number(x)
        middle = lambda w: (w["s"] + w["e"]) / 2
        inside = " ".join(w["w"] for w in words[n] if x["in"] <= middle(w) < x["out"])
        got = {"id": x["id"], "src": n, "in": x["in"], "out": x["out"], "from": mm(x["in"]), "length": round(x["out"] - x["in"], 1),
               "why": why, "removed": removed, "words": x.get("text") or inside,
               "before": " ".join(w["w"] for w in [w for w in words[n] if middle(w) < x["in"]][-8:]),
               "after": " ".join(w["w"] for w in [w for w in words[n] if middle(w) >= x["out"]][:8]),
               "join": joins.get((sources[n], round(x["in"], 3), round(x["out"], 3))) if removed else None}
        if pictures[n] and (not removed or x["out"] - x["in"] > 3):
            got["strip"] = f"{x['id']}.jpg"
            strip(sources[n], x["in"], x["out"], os.path.join(folder, got["strip"]))
        return got

    takes = []
    for g in d["takes"]:
        n, group = number(g), {"id": g["id"], "takes": []}
        for t in g["takes"]:
            one = {"take": t["take"], "src": n, "in": t["in"], "out": t["out"], "from": mm(t["in"]), "words": t["words"], "used": t["used"]}
            if pictures[n]:
                one["strip"] = f"{g['id']}-{t['take']}.jpg"
                strip(sources[n], t["in"], t["out"], os.path.join(folder, one["strip"]))
            group["takes"].append(one)
        takes.append(group)
    open_ = [item(x, False, x["why"]) for x in d["decide"] if shown(x)] + \
        [item(x, False, x["reason"]) for x in d["suggested"] if shown(x)]
    return {"key": cutlist.sha256(path)[:16], "name": os.path.basename(sources[0]), "before": mm(d["stats"]["source_s"]),
            "after": mm(d["stats"]["cut_s"]), "decide": sorted(open_, key=lambda x: (x["src"], x["in"])), "takes": takes,
            "removed": [item(x, True, x["reason"]) for x in d["remove"] if shown(x)],
            "restored": [item(x, False, "put back earlier") for x in d.get("restored", [])]}


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Cut review: @NAME@</title>
<style>
:root { color-scheme: light dark; --bg: #f6f6f4; --card: #fff; --ink: #1b1b1a; --soft: #5d5d59; --line: #d9d9d4; --mark: #175cd3; --on: #fff; --gone: #b42318 }
@media (prefers-color-scheme: dark) { :root { --bg: #141413; --card: #1f1f1d; --ink: #f1f1ee; --soft: #a9a9a3; --line: #3a3a36; --mark: #8ab4ff; --on: #0f1a2e; --gone: #ff9a8f } }
* { box-sizing: border-box }
body { margin: 0; background: var(--bg); color: var(--ink); font: 17px/1.45 system-ui, sans-serif; padding: 20px 16px calc(96px + env(safe-area-inset-bottom)) }
main { max-width: 680px; margin: 0 auto }
h1 { font-size: 24px; line-height: 1.2; margin: 0 0 4px; overflow-wrap: anywhere }
h2 { font-size: 20px; margin: 32px 0 10px }
p { margin: 0 }
.soft { color: var(--soft); font-size: 15px }
article { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 14px; margin: 0 0 12px }
article p { overflow-wrap: anywhere }
.words { margin: 8px 0 }
s { color: var(--gone) }
img { width: 100%; border-radius: 6px; display: block; margin: 8px 0 }
.row { display: flex; gap: 8px; margin-top: 10px }
button { font: inherit; min-height: 48px; padding: 8px 12px; border-radius: 10px; border: 1px solid var(--line); background: transparent; color: var(--ink); flex: 1; cursor: pointer; touch-action: manipulation }
button:focus-visible { outline: 3px solid var(--mark); outline-offset: 2px }
button[aria-pressed=true], #save { background: var(--mark); border-color: var(--mark); color: var(--on) }
button.playing { border-color: var(--mark); box-shadow: inset 0 0 0 1px var(--mark) }
footer { position: fixed; inset: auto 0 0 0; background: var(--card); border-top: 1px solid var(--line); padding: 10px 16px calc(10px + env(safe-area-inset-bottom)) }
footer div { max-width: 680px; margin: 0 auto; display: flex; gap: 12px; align-items: center }
footer p { flex: 1; font-size: 15px }
#save { flex: 0 0 120px }
</style>
</head>
<body>
<main></main>
<footer><div><p id="state" role="status"></p><button id="save">Save</button></div></footer>
<script id="data" type="application/json">@DATA@</script>
<script>
const data = JSON.parse(document.getElementById("data").textContent)
const main = document.querySelector("main"), state = document.getElementById("state")
const store = "cut-review-" + data.key
let chosen = {}
try { chosen = JSON.parse(localStorage.getItem(store)) || {} } catch (e) {}
const make = (tag, props = {}, ...kids) => { const el = Object.assign(document.createElement(tag), props); el.append(...kids); return el }

const players = {}
let playing = null
function stop() {
  if (!playing) return
  playing.audio.pause(); clearInterval(playing.timer); playing.button.classList.remove("playing"); playing = null
}
function play(button, file, from, to) {
  const again = playing && playing.button === button
  stop()
  if (again) return
  const audio = players[file] = players[file] || new Audio(file)
  const begin = () => { audio.currentTime = Math.max(from, 0); audio.play() }
  playing = { audio, button, timer: setInterval(() => { if (audio.currentTime >= to || audio.ended) stop() }, 15) }
  button.classList.add("playing")
  audio.readyState ? begin() : (audio.addEventListener("loadedmetadata", begin, { once: true }), audio.load())
}
const player = (text, file, from, to) => { const b = make("button", { type: "button", textContent: text }); b.onclick = () => play(b, file, from, to); return b }

function choice(id, options) {
  const row = make("div", { className: "row" })
  for (const [value, text] of options) {
    const b = make("button", { type: "button", textContent: text })
    b.dataset.id = id; b.dataset.value = value
    b.onclick = () => {
      if (chosen[id] === value) delete chosen[id]; else chosen[id] = value
      try { localStorage.setItem(store, JSON.stringify(chosen)) } catch (e) {}
      show()
    }
    row.append(b)
  }
  return row
}
function card(x) {
  const words = make("p", { className: "words" }, x.before + " ", make(x.removed ? "s" : "strong", { textContent: x.words || "(silence)" }), " " + x.after)
  const box = make("article", {}, make("p", { className: "soft", textContent: `${x.id}, at ${x.from}, ${x.length} s. ${x.why}` }), words)
  if (x.strip) box.append(make("img", { src: x.strip, alt: "Five frames from this part", loading: "lazy" }))
  const sound = make("div", { className: "row" })
  if (x.join !== null) sound.append(player("Play the join", "cut.m4a", x.join - 2, x.join + 2))
  sound.append(player(x.removed ? "Play removed part" : "Play this part", `source${x.src}.m4a`, x.in - 0.5, x.out + 0.5))
  box.append(sound, choice(x.id, [["keep", x.removed ? "Put it back" : "Keep it"], ["cut", x.removed ? "Leave it out" : "Cut it"]]))
  return box
}
function takes(g) {
  const box = make("article", {}, make("p", { className: "soft", textContent: `${g.id}: the same line, ${g.takes.length} takes` }))
  for (const t of g.takes) {
    box.append(make("p", { className: "words", textContent: `Take ${t.take}${t.used ? " (in the cut now)" : ""}: ${t.words}` }))
    if (t.strip) box.append(make("img", { src: t.strip, alt: `Five frames from take ${t.take}`, loading: "lazy" }))
    const row = choice(g.id, [[t.take, `Use take ${t.take}`]])
    row.prepend(player("Play", `source${t.src}.m4a`, t.in - 0.1, t.out + 0.2))
    box.append(row)
  }
  return box
}
function section(title, items, draw) { if (items.length) main.append(make("h2", { textContent: title }), ...items.map(draw)) }

function decisions() {
  const out = { restore: [], cut: [], takes: {}, places: {} }
  for (const x of [...data.decide, ...data.removed, ...data.restored]) {
    if (!chosen[x.id]) continue
    out[chosen[x.id] === "keep" ? "restore" : "cut"].push(x.id)
    out.places[x.id] = { src: x.src, in: x.in, out: x.out }
  }
  for (const g of data.takes) if (chosen[g.id]) out.takes[g.id] = chosen[g.id]
  return out
}
function show(note) {
  for (const b of document.querySelectorAll("button[data-id]")) b.setAttribute("aria-pressed", String(chosen[b.dataset.id]) === b.dataset.value)
  const n = Object.keys(chosen).length
  state.textContent = note || (n ? `${n} chosen, kept on this device` : "Nothing chosen yet")
}
async function save() {
  const text = JSON.stringify(decisions(), null, 1), file = new File([text], "decisions.json", { type: "application/json" })
  if (location.protocol.startsWith("http")) {
    try { if ((await fetch("decisions.json", { method: "PUT", body: text })).ok) return show("Saved") } catch (e) {}
  }
  if (navigator.canShare && navigator.canShare({ files: [file] })) {
    try { await navigator.share({ files: [file] }); return show("Sent decisions.json") } catch (e) { return show("Not sent. Tap Save to try again") }
  }
  const link = make("a", { href: URL.createObjectURL(file), download: "decisions.json" })
  link.click()
  show("Downloaded decisions.json")
}
document.getElementById("save").onclick = save
main.append(make("h1", { textContent: "Cut review: " + data.name }),
  make("p", { className: "soft", textContent: `${data.before} becomes ${data.after}. ${data.removed.length} parts came out.` }))
section("Needs a decision", data.decide, card)
section("Takes", data.takes, takes)
section("Removed", data.removed, card)
section("Put back earlier", data.restored, card)
show()
</script>
</body>
</html>
"""


def page(data):
    text = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return PAGE.replace("@NAME@", html.escape(data["name"])).replace("@DATA@", text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("edl"); ap.add_argument("--out", type=output_path, help="default: review/ beside the EDL")
    a = ap.parse_args()
    path = cutlist.edl_path(a.edl)
    d = cutlist.load(path)
    if not d.get("made_from"):
        raise SystemExit(f"cut_review: {path} was not planned by cut_plan.py, so it has no removals to show. Plan it from its transcript first")
    old = cutlist.stale(path, d)
    if old:
        raise SystemExit("cut_review: the plan is out of date: " + "; ".join(old) + f"\nPlan again: {cutlist.replan_command(path)}")
    folder = a.out or os.path.join(os.path.dirname(os.path.abspath(path)), "review")
    os.makedirs(folder, exist_ok=True)
    data = collect(path, d, folder)
    with open(os.path.join(folder, "index.html"), "w", encoding="utf-8") as f:
        f.write(page(data))
    saved = os.path.join(folder, "decisions.json")
    if not os.path.exists(saved):  # answers already saved stay until the next Save
        with open(saved, "w", encoding="utf-8") as f:
            json.dump({"restore": [], "cut": [], "takes": {}, "places": {}}, f, indent=1)
    print(f"wrote {os.path.join(folder, 'index.html')}: {len(data['decide'])} to decide, {len(data['takes'])} repeated lines, "
          f"{len(data['removed'])} removals")
    print(f"after Save: {cutlist.replan_command(path)} --decisions {saved}".replace("\\", "/"))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
