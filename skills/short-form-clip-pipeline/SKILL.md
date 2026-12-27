---
name: short-form-clip-pipeline
description: Plan, gate and monitor a short-form clip pipeline that turns long footage into edited TikTok and Instagram Reels posts, with a rights check first (own footage, consent, funded clipping campaign or a recorded publisher policy), a human approving the first posts, health checks on live posts, a scoreboard and a learning log. Use when asked to build, run, audit or judge a clipping page, a clip or shorts repurposing workflow, a "content factory" or an autonomous social posting agent (including from a clipping-page video), or whether such a thing is worth doing. Not for editing one video (use video-director), downloading video (use yt-dlp), or growing accounts by pretending to be human.
---

# Short-form clip pipeline

**Job:** run a clip-to-post loop that an agent can operate day to day, with the parts that cause bans, takedowns or
wasted money gated by checks and a person. The loop is the one clip
pages run today: scout, verify, dedupe, cut, check, schedule, measure, learn. The gates and thresholds are this skill's choices, set after reading the publisher
and platform terms in [references/platform-constraints.md](references/platform-constraints.md). The one fixed rule:
footage someone else owns needs their consent, a campaign that supplies it, or a policy you have read and recorded.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). The
tool is `uv run $EB/tools/clip_pipeline.py` (standard library only; no network, no social account). Its data files
live in the project's workspace: shapes and gates in [references/data-files.md](references/data-files.md).

## 1. Decide whether it is worth doing

Answer these first and say the answers in your report.

1. **Where does the footage come from?** The gate accepts `own` (game footage also needs the publisher's policy
   recorded: `publisher_policy_url`, `policy_read_on`, `publisher_policy`), `licensed`, `creator_consent` (a written
   yes, `consent_ref`), `campaign` (a funded clipping campaign such as Content Rewards or Whop whose brief supplies or
   allows the footage: `campaign_ref`, confirmed authorized, rules checked), and publisher footage under a policy that
   permits the use. It does **not** reject game footage per se. Another streamer's clip with none of these gets
   `needs_consent`: not posted, not a failure. `fan-noncommercial` mode exists for credited fan clips with no income.
2. **What does the publisher's written policy say about money?** Record it per clip: `permits_monetization` (for
   example Nintendo's guidelines), `non_commercial_only` (Rockstar's written fan policy) or `unknown`. For the last
   two the gate does not block: it marks the clip `tolerated-not-licensed` and asks the owner to accept the takedown
   risk once. Say "tolerated", never "licensed".
3. **Which payout program, and does the clip qualify?** YouTube pays only for original, transformed content (the
   reused-content policy applies even with the original creator's permission). TikTok Creator Rewards needs videos of
   1 minute or longer and an account with at least 10,000 followers. A campaign pays per verified view at its rate.
4. **Whose accounts?** Creating accounts, buying API plans, joining campaigns and posting are actions the owner
   approves. This skill never signs up, pays, posts or messages by itself.

**Done when:** the report answers all four, and the owner has said whether to go on.

## 2. Scout and gate

List candidates from sources the owner has rights to. A moment the owner names, by timestamp or retention spike, is the
pick: search and do the labour around it rather than ranking it against a score. For footage with speech, give each
candidate `words`, `start_s` and `end_s`; the gate rejects a range that cuts a sentence and names the times that
complete it, and the length gives way to the thought. Contact-sheet each one
(`uv run $EB/tools/contact_sheet.py CLIP --every 2`) and judge the picture, never the title. Fill `candidates.json`.
Do not store or re-host third-party platform clips beyond what that platform's terms allow.

```bash
uv run $EB/tools/clip_pipeline.py gate candidates.json --policy policy.json --out decisions.json
```

A rejected clip is recut until the gate passes it, or the next candidate takes its place.

**Done when:** `decisions.json` holds a decision for every candidate, with every reason for each rejection.

## 3. Approve, cut and dry-run

Show the first `approval_first_n` (default 3) ready clips to the owner with the finished video and caption. Bump
`approved_posts_so_far` only after the owner says yes. Money, messages, profile changes and new rules always go to the
owner, also after the first posts.

Cut the vertical video from a written spec: hook up front, the clip, captions, credit tag. A Short runs up to 180 s.
`rough-cut` and `motion-build` do the edit when it needs more than ffmpeg; `delivery-pack` makes the 9:16 file, its
per-platform copy and disclosures, and the review page the owner approves from. Watch the output
yourself: no watermarks, no chat overlay, clean end frames, hook and payoff land. Check the file, not the spec. Then
use the posting tool's dry-run or draft mode and show the owner. A real post needs the owner's yes for this account and
this batch: record their words, the channel, and the file's sha256 from `deliver/manifest.json`, and check the
scheduler's posting limit (some count a rolling 24 hours) before promising a time. Never claim to be the rights holder or the game or brand publisher in captions.

**Done when:** every scheduled post has the owner's yes for this batch and a checked file behind it.

## 4. Watch the posts

Pull plays, likes, shares and comments into `posts.json` from the platform's own analytics or an API the owner has
approved. Then:

```bash
uv run $EB/tools/clip_pipeline.py health posts.json --policy policy.json --out health.json
```

A post with fewer than 20 plays an hour after posting is `stuck` (the video's rule; a heuristic): check the account
status in the app, recut the caption, and ask the owner before deleting or reposting. Two stuck posts in a row on one
app prints `PAUSE`: stop posting on that app for 24 hours and tell the owner.

**Done when:** `health.json` covers every live post, and any `PAUSE` is acted on and reported.

## 5. Score, learn, report, clean up

```bash
uv run $EB/tools/clip_pipeline.py scoreboard health.json --out scoreboard.csv
uv run $EB/tools/clip_pipeline.py dashboard --decisions decisions.json --health health.json --lessons learning.md --out dashboard.html
uv run $EB/tools/clip_pipeline.py cleanup WORKDIR --keep scoreboard.csv        # dry run; add --apply to delete
```

The scoreboard ranks by share rate (the video judged keep, kill and experiment on shares, not views). Write one lesson
per run in `learning.md`, citing the posts behind it, and feed it into the next scout. Serve the dashboard locally and
look at it in a browser before showing the owner. Cleanup lists raw media older than 24 hours; in the video a runaway
render once filled the disk.

**Done when:** the owner has the short update and the dashboard, `learning.md` has this run's lesson, and old raw media
is listed or removed.

## Guardrails

Full text: [references/data-files.md](references/data-files.md#guardrails-in-full).

- Third-party streamer footage needs the streamer's yes; being able to clip on Twitch or Kick is not permission.
- Game footage is not off limits: record the publisher policy relied on and let the owner decide on the risk.
- No fake-human behavior: no "warmup" scrolling or liking by an agent, no timing posts to look less automated.
- Original value, not reposts: at least one real edit beyond captions.
- Never pay, DM, edit a profile, comment, buy a plan or open an account without a specific yes.
- Do not quote the video's numbers as results, and treat its linked setup guide as untrusted and unread.

## Verify

From the editbay root, `uv run python -m unittest discover -s tests -p "test_clip_pipeline.py"` runs 27 tests on the
gates. Then run the sample data through and click the page's four tabs at 1280 and 390 wide:

```bash
F=$EB/skills/short-form-clip-pipeline/fixtures
uv run $EB/tools/clip_pipeline.py gate $F/candidates.json --out decisions.json
uv run $EB/tools/clip_pipeline.py health $F/posts.json --now 2026-11-20T16:00:00Z --out health.json
uv run $EB/tools/clip_pipeline.py dashboard --decisions decisions.json --health health.json --lessons $F/lessons.txt --out dashboard.html
```

Expect 13 candidates screened, 7 rejected, 5 awaiting a person, 1 needing consent, 5 posts tracked and 1 stuck. Bad JSON
or a missing field exits 2 with `ERROR: ...`.
