#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Gate, health-check and report on a short-form clip pipeline (short-form-clip-pipeline skill; standard library only).

Subcommands (all read JSON, none touches the network or any social account):

  gate        candidates.json  -> decisions.json   rights (own, consent, campaign, publisher policy), freshness, subject, dedupe, edits, QA, content, approval, sentence edges
  health      posts.json       -> health.json      stuck / too-early / ok per post, share rate
  scoreboard  posts.json       -> scoreboard.csv   one row per post, ranked by share rate
  dashboard   --decisions --health -> dashboard.html   static page: at a glance, gate results, post health, lessons
  cleanup     DIR              -> list (default) or delete raw media older than the limit

A candidate with "words" (a words.json beside candidates.json), "start_s" and "end_s" is also checked for sentence
edges: the first spoken word starts a sentence and the last one ends one. A time the creator gives is the pick; the
gate only widens it to the whole sentence, and length limits give way to the thought.

Numeric defaults come from a video's claims and are this skill's choices, not platform rules.
Override any of them with --policy policy.json.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from output_path import output_path

DEFAULT_POLICY = {
    "rights_mode": "strict",            # strict | fan-noncommercial
    "max_age_hours": 24,                # freshness window (video: clips under 24 h old)
    "dedupe_pages": 3,                  # skip when this many other pages already posted it
    "min_edits": 1,                     # at least one real transformation beyond a caption
    "approval_first_n": 3,              # human approves the first N posts
    "approved_posts_so_far": 0,
    "stuck_plays": 20,                  # video: under 20 plays ...
    "stuck_after_minutes": 60,          # ... after 1 hour = stuck
    "blocked_content": ["sexual", "animal_harm", "minors", "hate", "leak", "spoiler_ending"],
    "raw_media_max_age_hours": 24,
    "pause_after_stuck": 2,             # video: two stuck posts in a row ...
    "pause_hours": 24,                  # ... pause that app for 24 h
    "creator_rewards_min_seconds": 60,  # TikTok Creator Rewards eligible videos are 1 minute or longer
}

THIRD_PARTY_SOURCES = {"third_party_fan", "third_party_stream"}
PUBLISHER_STANCES = {"permits_monetization", "non_commercial_only", "unknown"}
TRANSFORMATIVE = {"hook", "commentary", "flashback", "facecam", "reframe", "zoom", "voiceover", "split_screen", "recut"}
QA_KEYS = ("hook", "payoff", "no_watermark", "no_chat_overlay", "end_frames_clean")


def load_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def merged_policy(path: str | None) -> dict:
    policy = dict(DEFAULT_POLICY)
    if path:
        extra = load_json(path)
        unknown = set(extra) - set(DEFAULT_POLICY)
        if unknown:
            raise SystemExit(f"unknown policy keys: {sorted(unknown)}")
        policy.update(extra)
    if policy["rights_mode"] not in ("strict", "fan-noncommercial"):
        raise SystemExit("rights_mode must be strict or fan-noncommercial")
    return policy


def edge_problems(c: dict, base: Path) -> list[str]:
    """Where the chosen range cuts a sentence, with the time that completes it."""
    data = load_json(base / c["words"])
    words = [{"text": w["text"], "start": w["start"], "end": w["end"]} for w in data] if isinstance(data, list) else [
        {"text": w[2], "start": w[0], "end": w[1]} for s in data["segments"] for w in s["words"]]
    start, end = float(c["start_s"]), float(c["end_s"])
    inside = [i for i, w in enumerate(words) if start <= (w["start"] + w["end"]) / 2 <= end]
    if not inside:
        return [f"edges: no words between {start} and {end} s in {c['words']}"]
    ends = [w["text"].strip().rstrip("\"')]").endswith((".", "!", "?", "\u2026", "\u3002")) for w in words]
    first, last, problems = inside[0], inside[-1], []
    if first and not ends[first - 1]:
        head = next((i for i in range(first, 0, -1) if ends[i - 1]), 0)
        problems.append(f"edges: starts mid-sentence on '{words[first]['text'].strip()}'; set start_s {words[head]['start']}")
    if not ends[last]:
        tail = next((i for i in range(last, len(words)) if ends[i]), len(words) - 1)
        problems.append(f"edges: ends mid-sentence on '{words[last]['text'].strip()}'; set end_s {words[tail]['end']}")
    return problems


def gate_candidate(c: dict, policy: dict, base: Path = Path(".")) -> dict:
    reasons: list[str] = []
    notes: list[str] = []
    consent_needed: list[str] = []
    needs_person: list[str] = []
    monetization = "allowed"

    source = c.get("source_type")
    if source in ("own", "licensed"):
        pass
    elif source == "creator_consent":
        if not c.get("consent_ref"):
            reasons.append("rights: creator_consent without a consent_ref (message, email or release)")
    elif source == "campaign":
        if not c.get("campaign_ref"):
            reasons.append("rights: campaign clip without a campaign_ref (the brief or campaign page)")
        elif c.get("campaign_footage_authorized") is not True:
            reasons.append("rights: footage is not confirmed as supplied or allowed by the campaign brief")
        elif c.get("campaign_rules_checked") is not True:
            reasons.append("rights: campaign rules (overlay, disclosure, platforms, source streams) not checked")
        else:
            notes.append("campaign footage is licensed for that campaign only")
    elif source in THIRD_PARTY_SOURCES:
        if policy["rights_mode"] == "strict":
            consent_needed.append("third-party footage: get the streamer's or creator's consent, or join a campaign that supplies it")
        else:
            monetization = "blocked"
            notes.append("fan-noncommercial: no income, no promotion of a product or service, credit the creator")
            if not c.get("credit"):
                reasons.append("rights: fan use requires crediting the original creator")
    else:
        reasons.append(f"rights: unknown source_type {source!r}")

    if c.get("game_footage") is True:
        url = c.get("publisher_policy_url")
        stance = c.get("publisher_policy")
        if not url or not c.get("policy_read_on"):
            reasons.append("publisher: game footage needs publisher_policy_url and policy_read_on (record the policy you read)")
        elif stance not in PUBLISHER_STANCES:
            reasons.append(f"publisher: publisher_policy must be one of {sorted(PUBLISHER_STANCES)}")
        elif c.get("monetized", True) is False:
            notes.append("not monetized: publisher policies for fan footage are generally satisfied")
        elif stance == "permits_monetization":
            notes.append("publisher policy permits monetization; conditions still apply (commentary, release date, listed programs)")
        elif c.get("owner_accepted_publisher_risk") is not True:
            monetization = "tolerated-not-licensed"
            needs_person.append(f"publisher policy is {stance.replace('_', '-')}: monetized use is not licensed and can be taken down; the owner must accept that risk")
        else:
            monetization = "tolerated-not-licensed"
            notes.append(f"owner accepted the publisher risk ({stance.replace('_', '-')})")

    if c.get("program") == "tiktok_creator_rewards":
        if (c.get("duration_s") or 0) < policy["creator_rewards_min_seconds"]:
            reasons.append(f"program: TikTok Creator Rewards needs {policy['creator_rewards_min_seconds']} s or longer (has {c.get('duration_s')})")
        if c.get("sponsored") is True:
            reasons.append("program: sponsored content is not eligible for TikTok Creator Rewards")

    age = c.get("age_hours")
    if age is None:
        reasons.append("freshness: age_hours missing")
    elif age > policy["max_age_hours"]:
        reasons.append(f"freshness: {age}h old, limit {policy['max_age_hours']}h")

    if c.get("subject_verified") is not True:
        reasons.append("subject: no proof frame confirming the clip is on topic")

    pages = c.get("pages_already_posted", 0)
    if pages >= policy["dedupe_pages"]:
        reasons.append(f"dedupe: already on {pages} other pages (limit {policy['dedupe_pages']})")

    edits = set(c.get("edits", []))
    real = edits & TRANSFORMATIVE
    if len(real) < policy["min_edits"]:
        reasons.append(f"edits: needs {policy['min_edits']} transformation beyond captions (has {sorted(real) or 'none'})")

    qa = c.get("qa", {})
    missing = [k for k in QA_KEYS if qa.get(k) is not True]
    if missing:
        reasons.append("qa: failed or unchecked " + ", ".join(missing))

    if c.get("words"):
        reasons.extend(edge_problems(c, base))

    flags = set(c.get("content_flags", [])) & set(policy["blocked_content"])
    if flags:
        reasons.append("content: blocked category " + ", ".join(sorted(flags)))

    if reasons:
        decision = "reject"
        monetization = "n/a"
    elif consent_needed:
        decision = "needs_consent"
        monetization = "n/a"
        notes.extend(consent_needed)
    elif needs_person:
        decision = "needs_human_approval"
        notes.extend(needs_person)
    elif policy["approved_posts_so_far"] < policy["approval_first_n"]:
        decision = "needs_human_approval"
        notes.append(f"first {policy['approval_first_n']} posts need a person ({policy['approved_posts_so_far']} approved so far)")
    else:
        decision = "ready_for_dry_run_schedule"

    return {"id": c.get("id"), "title": c.get("title"), "decision": decision, "reasons": reasons, "notes": notes, "monetization": monetization, "credit": c.get("credit")}


def cmd_gate(args) -> int:
    policy = merged_policy(args.policy)
    candidates = load_json(args.candidates)
    if not isinstance(candidates, list):
        raise SystemExit("candidates.json must be a list")
    decisions = [gate_candidate(c, policy, Path(args.candidates).parent) for c in candidates]
    summary: dict[str, int] = {}
    for d in decisions:
        summary[d["decision"]] = summary.get(d["decision"], 0) + 1
    out = {"schema": "clip-gate/v1", "policy": policy, "summary": summary, "decisions": decisions}
    Path(args.out).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    for d in decisions:
        print(f"{d['id']:<8} {d['decision']:<28} {'; '.join(d['reasons']) or '-'}")
    return 0


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def health_post(p: dict, policy: dict, now: datetime) -> dict:
    posted = parse_time(p["posted_at"])
    minutes = (now - posted).total_seconds() / 60
    plays = int(p.get("plays", 0))
    shares = int(p.get("shares", 0))
    if minutes < 0:
        status, action = "scheduled", "none"
    elif minutes < policy["stuck_after_minutes"]:
        status, action = "too_early", "wait"
    elif plays < policy["stuck_plays"]:
        status = "stuck"
        action = "check account status, recut caption, then ask a person before deleting or reposting"
    else:
        status, action = "ok", "none"
    return {
        "id": p["id"], "platform": p.get("platform"), "title": p.get("title"), "minutes_since_post": round(minutes),
        "plays": plays, "likes": int(p.get("likes", 0)), "shares": shares,
        "share_rate": round(shares / plays, 4) if plays else None,
        "status": status, "action": action,
    }


def pause_platforms(results: list[dict], posts: list[dict], consecutive: int) -> list[str]:
    """Platforms whose most recent judged posts (stuck or ok) are all stuck."""
    when = {p["id"]: p["posted_at"] for p in posts}
    paused = []
    for platform in sorted({r["platform"] for r in results if r["platform"]}):
        judged = sorted((r for r in results if r["platform"] == platform and r["status"] in ("stuck", "ok")), key=lambda r: parse_time(when[r["id"]]))
        if len(judged) >= consecutive and all(r["status"] == "stuck" for r in judged[-consecutive:]):
            paused.append(platform)
    return paused


def cmd_health(args) -> int:
    policy = merged_policy(args.policy)
    now = parse_time(args.now) if args.now else datetime.now(timezone.utc)
    posts = load_json(args.posts)
    results = [health_post(p, policy, now) for p in posts]
    stuck = [r for r in results if r["status"] == "stuck"]
    paused = pause_platforms(results, posts, policy["pause_after_stuck"])
    out = {"schema": "clip-health/v1", "now": now.isoformat(), "stuck": len(stuck), "pause_recommended": paused, "posts": results}
    Path(args.out).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    for r in results:
        print(f"{r['id']:<8} {r['platform'] or '-':<10} {r['status']:<10} plays={r['plays']:<6} {r['action']}")
    for platform in paused:
        print(f"PAUSE {platform}: last {policy['pause_after_stuck']} judged posts were stuck; stop posting there for {policy['pause_hours']} h and tell a person")
    return 0


def cmd_scoreboard(args) -> int:
    health = load_json(args.health)["posts"]
    ranked = sorted(health, key=lambda r: (r["share_rate"] is None, -(r["share_rate"] or 0)))
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["rank", "id", "platform", "plays", "likes", "shares", "share_rate", "status"])
        for i, r in enumerate(ranked, 1):
            writer.writerow([i, r["id"], r["platform"], r["plays"], r["likes"], r["shares"], "" if r["share_rate"] is None else r["share_rate"], r["status"]])
    print(f"wrote {args.out} ({len(ranked)} rows, ranked by share rate)")
    return 0


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<link rel="icon" href="data:,">
<style>
:root{--bg:#0f1115;--card:#171a21;--line:#262b36;--text:#e8eaf0;--soft:#9aa3b5;--ok:#3ecf8e;--warn:#f5a524;--bad:#f0616d;--accent:#6ea8fe}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,sans-serif}
main{max-width:1040px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:22px;margin:0 0 4px}.sub{color:var(--soft);margin:0 0 16px}
.banner{border:1px solid var(--warn);background:#2a2110;color:#ffd58a;border-radius:10px;padding:10px 14px;margin-bottom:16px}
nav{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}
nav button{background:var(--card);color:var(--soft);border:1px solid var(--line);border-radius:999px;padding:6px 14px;font:inherit;cursor:pointer}
nav button[aria-selected=true]{color:var(--text);border-color:var(--accent)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
.card b{display:block;font-size:26px}.card span{color:var(--soft);font-size:13px}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--soft);font-weight:500;font-size:13px}
tr:last-child td{border-bottom:0}.pill{display:inline-block;border-radius:999px;padding:1px 10px;font-size:12px;border:1px solid}
.reject,.stuck{color:var(--bad);border-color:var(--bad)}.needs_human_approval,.needs_consent,.too_early{color:var(--warn);border-color:var(--warn)}
.ready_for_dry_run_schedule,.ok{color:var(--ok);border-color:var(--ok)}.scheduled{color:var(--soft);border-color:var(--soft)}
.tbl{overflow-x:auto}td:first-child{white-space:nowrap}.reason{color:var(--soft);font-size:13px;margin:2px 0 0;padding-left:16px}
section[hidden]{display:none}.filter{margin:0 0 12px}.filter select{background:var(--card);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 10px;font:inherit}
@media(max-width:560px){th,td{padding:8px}#gates th:nth-child(4),#gates td:nth-child(4){display:none}}
</style></head><body><main>
<h1>__TITLE__</h1><p class="sub">__SUB__</p>
<div class="banner" role="note">SAMPLE DATA. Nothing here was posted or scraped. This page only shows what the gates and health check decide.</div>
<nav role="tablist" aria-label="Sections">
<button role="tab" aria-selected="true" data-tab="glance">At a glance</button>
<button role="tab" aria-selected="false" data-tab="gates">Gate decisions</button>
<button role="tab" aria-selected="false" data-tab="health">Post health</button>
<button role="tab" aria-selected="false" data-tab="lessons">Lessons</button></nav>
<section id="glance">__GLANCE__</section>
<section id="gates" hidden><div class="filter"><label>Show <select id="gate-filter"><option value="all">all decisions</option><option value="reject">rejected</option><option value="needs_human_approval">needs approval</option><option value="needs_consent">needs consent</option><option value="ready_for_dry_run_schedule">ready for dry run</option></select></label></div><div class="tbl">__GATES__</div></section>
<section id="health" hidden><div class="tbl">__HEALTH__</div></section>
<section id="lessons" hidden>__LESSONS__</section>
</main><script>
const tabs=[...document.querySelectorAll('[role=tab]')];
tabs.forEach(t=>t.addEventListener('click',()=>{tabs.forEach(x=>x.setAttribute('aria-selected',x===t));
document.querySelectorAll('main > section').forEach(s=>s.hidden=s.id!==t.dataset.tab);}));
document.getElementById('gate-filter').addEventListener('change',e=>{
document.querySelectorAll('#gates tbody tr').forEach(r=>r.hidden=e.target.value!=='all'&&r.dataset.decision!==e.target.value);});
</script></body></html>
"""


def pill(value: str) -> str:
    return f'<span class="pill {html.escape(value)}">{html.escape(value.replace("_", " "))}</span>'


def share_text(p: dict) -> str:
    return "" if p["share_rate"] is None else "{:.1%}".format(p["share_rate"])


def cmd_dashboard(args) -> int:
    gate = load_json(args.decisions)
    health = load_json(args.health)
    decisions = gate["decisions"]
    posts = health["posts"]
    total_plays = sum(p["plays"] for p in posts)
    stuck = [p for p in posts if p["status"] == "stuck"]
    glance = '<div class="grid">' + "".join(
        f'<div class="card"><b>{html.escape(str(v))}</b><span>{html.escape(k)}</span></div>'
        for k, v in [
            ("candidates screened", len(decisions)),
            ("rejected by a gate", gate["summary"].get("reject", 0)),
            ("waiting for a person", gate["summary"].get("needs_human_approval", 0)),
            ("need consent first", gate["summary"].get("needs_consent", 0)),
            ("posts tracked", len(posts)),
            ("total plays", total_plays),
            ("stuck posts", len(stuck)),
        ]
    ) + "</div>"
    for platform in health.get("pause_recommended", []):
        glance += f'<p class="banner">Pause recommended on {html.escape(platform)}: the last stuck posts came back to back. A person decides when to resume.</p>'
    if stuck:
        glance += "".join(f'<p class="banner">{html.escape(s["id"])} is stuck: {s["plays"]} plays after {s["minutes_since_post"]} minutes. Next step: {html.escape(s["action"])}.</p>' for s in stuck)

    gate_rows = "".join(
        f'<tr data-decision="{html.escape(d["decision"])}"><td>{html.escape(str(d["id"]))}</td><td>{html.escape(str(d["title"]))}</td><td>{pill(d["decision"])}'
        + ("<ul class=reason>" + "".join(f"<li>{html.escape(r)}</li>" for r in d["reasons"] + d["notes"]) + "</ul>" if d["reasons"] or d["notes"] else "")
        + f'</td><td>{html.escape(d["monetization"])}</td></tr>'
        for d in decisions
    )
    gates = f"<table><thead><tr><th>ID</th><th>Clip</th><th>Decision and why</th><th>Monetization</th></tr></thead><tbody>{gate_rows}</tbody></table>"

    health_rows = "".join(
        f'<tr><td>{html.escape(p["id"])}</td><td>{html.escape(str(p["platform"]))}</td><td>{p["plays"]}</td><td>{p["shares"]}</td>'
        f'<td>{share_text(p)}</td><td>{pill(p["status"])}</td></tr>'
        for p in posts
    )
    hl = f"<table><thead><tr><th>ID</th><th>Platform</th><th>Plays</th><th>Shares</th><th>Share rate</th><th>Status</th></tr></thead><tbody>{health_rows}</tbody></table>"

    lessons_text = Path(args.lessons).read_text(encoding="utf-8") if args.lessons else "No lessons file supplied."
    lessons = '<div class="card">' + "".join(f"<p>{html.escape(line)}</p>" for line in lessons_text.splitlines() if line.strip()) + "</div>"

    page = (PAGE.replace("__TITLE__", html.escape(args.title)).replace("__SUB__", html.escape(args.subtitle))
            .replace("__GLANCE__", glance).replace("__GATES__", gates).replace("__HEALTH__", hl).replace("__LESSONS__", lessons))
    Path(args.out).write_text(page, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


def cmd_cleanup(args) -> int:
    policy = merged_policy(args.policy)
    limit = (args.max_age_hours if args.max_age_hours is not None else policy["raw_media_max_age_hours"]) * 3600
    root = Path(args.dir).resolve()
    if not root.is_dir():
        raise SystemExit(f"not a directory: {root}")
    keep = {s for s in (args.keep or [])}
    now = time.time()
    victims = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.name not in keep and now - path.stat().st_mtime > limit:
            victims.append(path)
    for path in victims:
        print(("deleting " if args.apply else "would delete ") + str(path))
        if args.apply:
            path.unlink()
    print(f"{len(victims)} file(s) {'deleted' if args.apply else 'listed (dry run; pass --apply to delete)'}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gate"); g.add_argument("candidates"); g.add_argument("--policy"); g.add_argument("--out", type=output_path, default="decisions.json"); g.set_defaults(fn=cmd_gate)
    h = sub.add_parser("health"); h.add_argument("posts"); h.add_argument("--policy"); h.add_argument("--now"); h.add_argument("--out", type=output_path, default="health.json"); h.set_defaults(fn=cmd_health)
    s = sub.add_parser("scoreboard"); s.add_argument("health"); s.add_argument("--out", type=output_path, default="scoreboard.csv"); s.set_defaults(fn=cmd_scoreboard)
    d = sub.add_parser("dashboard"); d.add_argument("--decisions", required=True); d.add_argument("--health", required=True)
    d.add_argument("--lessons"); d.add_argument("--title", default="Clip pipeline"); d.add_argument("--subtitle", default="Gate decisions and post health"); d.add_argument("--out", type=output_path, default="dashboard.html"); d.set_defaults(fn=cmd_dashboard)
    c = sub.add_parser("cleanup"); c.add_argument("dir"); c.add_argument("--policy"); c.add_argument("--max-age-hours", type=float); c.add_argument("--keep", action="append"); c.add_argument("--apply", action="store_true"); c.set_defaults(fn=cmd_cleanup)

    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except (KeyError, ValueError, json.JSONDecodeError, OSError) as error:
        print(f"ERROR: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
