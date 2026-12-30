---
name: film-critic
description: Bounded blind critic review for a rendered video. A fresh-context critic that never saw the build measures the render, ranks timestamped P0/P1/P2 problems, and for a promo compares it side by side with a named reference; a tool computes ship or one-more-pass; the builder fixes the blockers, and a new critic verifies. Three rounds at most; a reproduced P0 blocks, and so does a promo that loses to its reference; the master is frozen and delivered before any polish. Use after render-verify passes, when asked to critique, polish, or run review rounds on a video.
---

# Film critic

`render-verify` is the builder's own gate: it proves the file has no defect. This skill is the **blind** second opinion on
whether it is any good. A critic that saw none of the building gets only the
render, the brief, the references, and the previous round's findings. It measures for itself.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). `$FC`
is this skill's folder. Tools run as `uv run $EB/tools/<tool>.py`. Work in `qa/critic/` inside the project.

## Hard bounds

A fresh critic with an open brief finds about as many new things in round ten as in round one, so a loop that waits
for a clean verdict never ends. These bounds hold for every film. A brief may tighten them and may not loosen them.

- **Three rounds.** `critic_gate.py` opens each round folder and closes the loop after the third. More rounds take the
  owner's own words for this film, passed as `--owner-quote`.
- **One critic a round.** A second lens in the same round merges into the one `findings.md`. It is not another round.
- **Two things block.** A reproduced P0: broken, false, unreadable, or failing a measured line of the quality bar, with
  the measurement or frame that reproduces it. And, for a promo, showreel, trailer or showcase, losing the side-by-side
  comparison with its named reference. P1 and P2 never cause another pass on their own. Taste is a P2 with the frame that shows it.
- **Round 1 discovers; rounds 2 and 3 verify.** Later critics get the earlier findings, mark each one, check for
  regressions, compare a promo with its reference again, and add a new finding when it is a P0.
- **Ratchet.** A re-render replaces the kept master when the picture or sound the finding names has changed, its
  measurement improved, and `verify_report.py --against` the kept master passes. Otherwise the kept master stays. Grain
  laid over a still window moves a number and leaves the window still: that is the same finding.
- **Deliver before polishing.** When other outputs are made from the master (delivery-pack encodes, cut-downs,
  uploads), freeze one master, finish every output from it, and only then consider another round. Never change a
  master that downstream work is still being built from.
- **The time budget is a stop.** Give the stop time from `EDIT.md` to the gate (`--stop-at`). When it passes, deliver
  the kept master with the open list, whatever the last verdict said.
- **After SHIP or the cap, stop.** No bug pass, no extra critic, no further master. Report.

## 1. Open and pack the round

```bash
uv run $EB/tools/critic_gate.py qa/critic --render renders/review.mp4                                     # explainer, talk, music
uv run $EB/tools/critic_gate.py qa/critic --render renders/review.mp4 --kind promo --reference refs/a.mp4 # anything meant to impress
```

`editbay go` runs this for a video made with it, on the file that just passed. Add `--stop-at 2026-11-28T21:00` when `EDIT.md` gives a stop time. The gate checks that this exact file passed
`verify_report.py` (and runs it when no report names the file), creates `qa/critic/round-N/`, and measures the render and each
reference into `metrics/` and `compare.md`. When the rounds or the time are used up it says so and exits 1: go to step 4.

The gate also writes `brief.md` from `EDIT.md` and the creator's words, and copies the findings of the rounds before. Add to
`brief.md` what they don't say: the call to action, the facts file path, the loudness target, and any line of the bar the
brief tightens (default in [references/quality-bar.md](references/quality-bar.md)). Leave out what you changed since the last
round: the critic discovers that. A round folder made any other way gets no verdict.

**Done when:** the gate opened the folder, and it holds exactly those inputs.

## 2. Dispatch one fresh critic

Spawn a new subagent each round, never a resumed one. Use the `film-critic` agent
([agents/film-critic.md](agents/film-critic.md); copy it into `~/.claude/agents/` to install it), or a
general-purpose agent handed [references/critic-brief.md](references/critic-brief.md) verbatim. Give it the round
folder path and the `$EB` and `$FC` paths. Run it with high effort and an explicit model. The critic writes `metrics/`
and returns the full `findings.md` text in its reply, since some harnesses block subagents from writing report files.
Save that reply verbatim to `qa/critic/round-N/findings.md`. HyperFrames runs through `hf.py` here too, which keeps frames
away from paid vision APIs. Then compute the verdict:

```bash
uv run $EB/tools/critic_gate.py qa/critic --verdict
```

It counts the P0 rows and, for a promo, the side-by-side table, and prints `SHIP`, `ONE MORE PASS` or `STOP: CAP REACHED`
with each blocker. That line is the round's verdict.

**Done when:** `--verdict` has printed the round's result.

## 3. Fix the blockers, keep or roll back

On `ONE MORE PASS`:

1. Commit or back up the kept master's source first.
2. Fix each blocker, biggest first. A promo that lost to its reference gets what the lost rows name: real material in
   place of placeholder shapes, depth or a camera that moves, transitions that carry something across the cut, one hero
   moment. A P1 rides along when it is in the same file and needs no extra render.
3. Re-render (inside the render budget in `EDIT.md`), then run
   `verify_report.py CANDIDATE --against KEPT --changed RANGES`. Keep the candidate when it passes and its targets
   improved. Otherwise the kept master stays and the ledger names the method as tried.
4. Append to `qa/critic/LEDGER.md`: finding id, what changed (file:line or a short description), the metric before
   and after, kept or rolled back.

Then go to step 1. The gate decides whether there is another round. On `SHIP`, on `STOP: CAP REACHED`, or when the
gate exits 1: go to step 4. Do not start another pass.

**Done when:** the ledger has the round, and the kept master is named in it by hash or commit.

## 4. Report and stop

Summarize from the ledger. List rounds used of the cap, findings fixed, partly fixed and still present, the final
quality-bar table (measured values, pass or fail), the last `compare.md`, open blockers when the cap or the stop time ended
the run. Separate what was measured from what was judged. Hand it over with the kept master; each question of
taste, like the music choice or whether a joke lands, comes as two finished versions to choose between.

**Done when:** the report is written and no round, render or critic is still running.

## Checklist

- [ ] Every round opened by `critic_gate.py`; never more than the cap
- [ ] One fresh critic per round, given only the round folder
- [ ] A promo was opened with its reference, and the verdict came from `critic_gate.py --verdict`
- [ ] Every blocker fixed; each candidate kept or rolled back in `LEDGER.md`
- [ ] Master frozen and delivered before any polish round
- [ ] Report separates measured from judged; open list handed over
