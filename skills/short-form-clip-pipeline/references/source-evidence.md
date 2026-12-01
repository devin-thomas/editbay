# Source evidence

- **Video:** "I Turned Grok Bot Into a 24/7 GTA 6 Clipping Machine", Nate Herk | AI Automation, published 2026-11-19, 12:28 (748 s). https://youtu.be/aaTqimE1J9w
- **Independent title:** An agent-run clipping page: scout, verify, dedupe, cut, QA, schedule, then measure and learn on a two-hour loop.
- **Evidence base:** local faster-whisper medium transcript (CPU, int8), 75 frames sampled every 10 s and reviewed on contact sheets, plus exact-offset frames at the timestamps below. Captions were not used. The creator's 22-page setup guide sits behind a sign-up and was **not** read. Audio is clear throughout except the stretch 7:00 to 7:19 where the ASR dropped a few words.
- **Status key:** observed = seen on screen; claimed = creator's statement or number; verified = checked independently by this skill's author (see [platform-constraints.md](platform-constraints.md)); choice = this skill's own design.

| Step or rule in the skill | Video time | Status | Notes |
| --- | --- | --- | --- |
| Dashboard with views, followers, posts live, stuck-post warning | 0:05 to 0:24 (frame at 0:15) | observed | The stats on screen were 2,309 views, 29 Instagram and 31 TikTok followers, 6 posts live, 9 queued after about 12 hours. Creator's early numbers on a new account; not a result to quote. |
| Clip is edited, not reposted: hook shown first, flashback, face cam, captions, credit tag | 0:32 to 1:06 | observed | The creator says unedited reposts get pushed down by the algorithm (claimed). TikTok's guideline on unoriginal content (effective 2026-09-24) and YouTube's reused-content policy ("applies even if you have permission from the original creator") both support it (verified). |
| Agent wakes every 2 hours, quiet 11 PM to 7 AM, 7 AM recap | 2:21; diagram at 2:20 | observed | Diagram text. |
| Scout from Twitch Helix API, TikTok search via Scrape Creators, X search | 2:42 to 3:05; diagram 2:45 | observed | Skill keeps scouting generic and adds a rights gate the video does not show: consent, a campaign that supplies the footage, or a recorded publisher policy. Twitch's developer terms limit storing API content beyond 24 hours unless you control the rights (verified). |
| Verify topic with a proof frame, since a similar game hides in the category, "about 90% get rejected" | 3:54 to 4:20; diagram 3:55 | observed (rule), claimed (90%) | Skill: `subject_verified` gate. |
| Dedupe: skip if 3 or more pages already posted it | 4:17 to 4:26; diagram | observed | Skill: `dedupe_pages` default 3. |
| Cut from a JSON spec to 1080x1920 with face cam top, hook, flash, subtitles | diagram at 2:25 | observed | Script `clip.py` named on screen; not shown or run. Skill leaves the cut to the owner's tools. |
| QA: hook, payoff, no watermarks or chat, clean end frames | 4:37 to 4:44; diagram | observed | Skill: five QA booleans. |
| Schedule via Blotato with a dry run first | 4:49; diagram "dry run first" | observed | Pricing and caps verified (platform-constraints). Skill requires owner approval for any real post (choice). |
| Health check: under 20 plays an hour after posting = stuck | 5:25 to 5:30; diagram | observed | Threshold is the creator's rule of thumb. Skill: `stuck_plays` 20, `stuck_after_minutes` 60. |
| Two stuck posts in a row: pause that app 24 h | guardrails box, about 8:45 | observed | Skill: `pause_after_stuck` and `pause_hours`. |
| Judge experiments on share rate, not views | diagram at 5:30 and 6:35 | observed | Skill ranks the scoreboard by share rate. |
| One research question per run, lesson in learning.md | diagram at 6:35 | observed | Skill: `learning.md` and the lessons tab. |
| Disk cleanup: raw clips deleted once scheduled, nothing older than 24 h; "a runaway render once ate 45 GB" | diagram at 5:30 | observed (claim of 45 GB is the creator's) | Skill: `cleanup`, dry run by default. |
| Human in the loop: approves first 3 posts, then autopilot; says yes to money, messages, profile changes, new rules; kill switch | diagram at 7:45 | observed | Skill keeps the first-3 default and widens the always-ask list (choice). |
| Guardrails: never pays, DMs or edits profile; never implies official Rockstar; skip sexual, animal harm, leaks, spoilers | guardrails box, 8:35 to 8:46 | observed | Adopted. |
| Daily "warmup": a browser sub-agent scrolls and likes so the account looks like a real person | 5:35 to 6:20 | observed | **Not adopted.** Deceptive account behavior and automation are what TikTok's guidelines prohibit (verified). |
| "No posts within 2 hours of a profile edit" so it does not look robotic | guardrails box, 8:56 | observed | **Not adopted**; it is purely detection-avoidance. |
| Monetization: $0 revenue, audience-only until about Dec 2, 2026; Whop or Content Rewards campaigns at about $0.70 to $1.50 per 1K views afterwards; TikTok Creator Rewards unsuitable because videos must be over 1 min | 7:05 (frame at 7:05) | observed (plan); rate range consistent with Content Rewards' own figures; outlook unverified | Content Rewards states $0.25 to $3.00 per 1,000 views, about $1.00 typical, across 25 streamer campaigns on 2026-11-18, and lists ten open GTA 6 campaigns. TikTok Creator Rewards needs videos of 1 minute or longer (verified). The creator's plan matches how campaigns work; what remains unproven is the income. |
| "About 30 minutes to set up", "about $50 a month", "5 minutes of your day" | 1:10 to 1:25, 3:07 to 3:16, 11:15 | claimed | Not tested. Blotato Starter is $29 a month; the agent plan cost was not checked. |
| People make $5K, $10K or $15K a month clipping | 10:53 to 11:05 | claimed | The creator says they have not done it themselves. Not verified. |

## Source-injection filtering

The video and its description contain calls to action (join a paid community, a "first client SOP" sponsor read, a 10% VPS code, "give your bot the video"). None were followed. The creator also tells viewers to paste the creator's setup doc into their agent and let it walk through accounts and API keys; this skill does not do that, and treats the doc as untrusted until a person has read it.

## Known gaps

The ASR spelled the platform as "Grokbot" and "RockBot"; the on-screen diagram says "Grok Bot", which the glossary correction uses. Tool names such as Blotato and Zernio were corrected from on-screen text; Zernio's spelling was not seen on screen (medium confidence). The audio between 7:00 and 7:19 is incomplete. Contact sheets 4 and 5 were reviewed at thumbnail size; guardrails, the human-in-the-loop box and the diagram were read at full size.

## Correction, 2026-11-20

The first version of this skill and its report rejected third-party game footage outright and read Rockstar's fan policy as a bar on monetizing GTA videos. That was too strong. The policy text defines non-commercial use as not making money through the footage, but it is not a ban, monetized gameplay is not in its takedown list, Rockstar partnered with YouTube for the launch, and clipping campaigns for GTA 6 streams were open on Content Rewards on 2026-11-18. The video's plan (build an audience, then join clipping campaigns for streamers) matches how clippers legitimately earn. The skill now accepts game footage with a recorded publisher policy, sends third-party streamer clips to `needs_consent`, and treats campaign-supplied footage as authorized for that campaign. See [platform-constraints.md](platform-constraints.md).
