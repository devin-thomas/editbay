---
name: film-critic
description: Bounded blind critic review for a rendered video. A fresh-context critic that never saw the build measures the render, ranks timestamped P0/P1/P2 problems, and returns ship or one-more-pass; the builder fixes reproduced P0s, and a new critic verifies. Three rounds at most, enforced by a gate tool; only a reproduced P0 blocks; the master is frozen and delivered before any polish. Use after render-verify passes, when asked to critique, polish, or run review rounds on a video.
---

# Film critic

The builder never judges its own work. `render-verify` is the builder's own gate: specs, black, freeze, loudness,
text size, contrast. This skill is the **blind** second opinion. A critic that saw none of the building gets only the
render, the brief, the references, and the previous round's findings. It measures for itself.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). `$FC`
is this skill's folder. Tools run as `uv run $EB/tools/<tool>.py`. Work in `qa/critic/` inside the project.

## Hard bounds

A fresh critic with an open brief finds about as many new things in round ten as in round one, so a loop that waits
for a clean verdict never ends. These bounds hold for every film. A brief may tighten them and may not loosen them.

- **Three rounds.** `critic_gate.py` opens each round folder and refuses a fourth. A higher cap needs the owner's own
  words for this film, passed as `--owner-quote`.
- **One critic a round.** A second lens in the same round merges into the one `findings.md`. It is not another round.
- **Only a reproduced P0 blocks.** A P0 is broken, false, unreadable, or fails a measured line of the quality bar,
  and comes with the measurement or frame that reproduces it. P1 and P2 never cause another pass on their own. Taste
  goes under "Needs a human".
- **Round 1 discovers; rounds 2 and 3 verify.** Later critics get the earlier findings, mark each one, check for
  regressions, and may add a new finding only when it is a P0.
- **Ratchet.** A re-render replaces the kept master only when its target finding improved and nothing that passed
  before now fails. Otherwise roll back to the kept master.
- **Deliver before polishing.** When other outputs are made from the master (delivery-pack encodes, cut-downs,
  uploads), freeze one master, finish every output from it, and only then consider another round. Never change a
  master that downstream work is still being built from.
- **The time budget is a stop.** Give the stop time from `EDIT.md` to the gate (`--stop-at`). When it passes, deliver
  the kept master with the open list, whatever the last verdict said.
- **After SHIP or the cap, stop.** No bug pass, no extra critic, no further master. Report.

## 1. Open and pack the round

```bash
uv run $EB/tools/critic_gate.py qa/critic [--stop-at 2026-11-28T21:00]
```

It prints the new `qa/critic/round-N/` folder, or exits 1 with `CAP REACHED` or `STOP`. On exit 1 go to step 4.
Never create a round folder by hand.

Put in the folder:

- `brief.md`: purpose, viewer, call to action, length and sizes, brand, facts file path, and the quality bar in force
  (default in [references/quality-bar.md](references/quality-bar.md)).
- The render path, plus reference video paths if any.
- For N > 1, every earlier round's `findings.md`. Leave out what you changed or believe you fixed: the critic must
  discover that.

**Done when:** the gate opened the folder, and it holds exactly those inputs and nothing from the build conversation.

## 2. Dispatch one fresh critic

Spawn a new subagent each round, never a resumed one. Use the `film-critic` agent
([agents/film-critic.md](agents/film-critic.md); copy it into `~/.claude/agents/` to install it), or a
general-purpose agent handed [references/critic-brief.md](references/critic-brief.md) verbatim. Give it the round
folder path and the `$EB` and `$FC` paths. Run it with high effort and an explicit model. The critic writes `metrics/`
and returns the full `findings.md` text in its reply, since some harnesses block subagents from writing report files.
Save that reply verbatim to `qa/critic/round-N/findings.md`. Tell the critic to run HyperFrames only through
`hf.py`, never `npx hyperframes`: with a Gemini/Google key set, `snapshot` sends frames to a vision API.

**Done when:** `findings.md` exists with a verdict line: `SHIP`, `ONE MORE PASS`, or on the last round
`STOP: CAP REACHED`.

## 3. Fix the P0s, keep or roll back

On `ONE MORE PASS`:

1. Commit or back up the kept master's source first.
2. Fix each reproduced P0, biggest first. A P1 rides along only when it is in the same file and needs no extra render.
3. Re-render (inside the render budget in `EDIT.md`), then run render-verify's gates on the candidate. Compare it with
   the kept master on every earlier finding's evidence and on the automated scans. Keep the candidate only when its
   targets improved and nothing that passed now fails. Otherwise roll back and record the method as tried.
4. Append to `qa/critic/LEDGER.md`: finding id, what changed (file:line or a short description), the metric before
   and after, kept or rolled back.

Then go to step 1. The gate decides whether there is another round. On `SHIP`, on `STOP: CAP REACHED`, or when the
gate exits 1: go to step 4. Do not start another pass.

**Done when:** the ledger has the round, and the kept master is named in it by hash or commit.

## 4. Report and stop

Summarize from the ledger. List rounds used of the cap, findings fixed, partly fixed and still present, the final
quality-bar table (measured values, pass or fail), open P0s if the cap or the stop time ended the run, and a short
list under "Needs a human": anything that was not measurable, like taste, the music choice, or whether a joke lands.
Separate what was measured from what was judged. The open list goes to the owner and `HUMAN_QUEUE.md`; it does not
start more work.

**Done when:** the report is written and no round, render or critic is still running.

## Checklist

- [ ] Every round opened by `critic_gate.py`; never more than the cap
- [ ] One fresh critic per round, given only the round folder
- [ ] Only reproduced P0s fixed; each kept or rolled back in `LEDGER.md`
- [ ] Master frozen and delivered before any polish round
- [ ] Report separates measured from judged; open list handed over
