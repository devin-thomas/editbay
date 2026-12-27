---
name: skill-retro
description: Fold what a run taught back into the skills that ran it. Collects the creator's feedback (liked, disliked, with timestamps), QA findings and repairs, and anything the creator had to repeat, decides which file owns each lesson, writes it there as a rule with a number, and ends with each lesson saved in your own brand, config or lessons file, where the next video reads it, and an issue text for editbay. Use after an edit is delivered or reviewed, when feedback arrives on a render, or when the same instruction has been given twice.
---

# Skill retro

A lesson helps the next video only when it is written where that video's tools read it. If the creator had to say it twice,
the second time belongs in a file; if QA had to fix it twice, the first fix belongs upstream.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder).

## 1. Collect

Gather into `RETRO.md` (format: [references/retro-format.md](references/retro-format.md)):
- the creator's notes, each tied to a timestamp or a file;
- QA findings and repairs from `qa/REPORT.md`, with which pass fixed them;
- instructions that appeared in more than one prompt or brief;
- anything slow, flaky, or surprising in the tools (with the measurement);
- the review notes in `review/notes.json`;
- anything written by hand for this video that the last video also wrote by hand.

Then let the scan find the rest, across this project and earlier ones that still hold lessons:

```bash
uv run $EB/tools/retro_scan.py PROJECT [PROJECT ...]
```

It lists scripts editbay does not have (with line counts and the closest tool), retro and playbook rows with an empty
`applied` cell, and `learning/inbox/` files still marked new.

**Done when:** every note, finding, repeat, surprise and scan line is a row with its evidence.

## 2. Decide where each lesson lives

| Lesson is about | Where it goes, and what reads it |
|---|---|
| one brand's look, voice, or forbidden devices | the brand profile (`~/.config/editbay/brands/NAME.json`, or `BRAND.json` in the project): scaffold, text check, verify |
| words the transcript gets wrong, or how a name is said | `transcript/glossary.json`; for captions, `fixes` in `beats/captions.json` |
| a machine, path, voice, or delivery profile | `~/.config/editbay/config.json`; for one project, its `editbay.json`: every tool |
| the numbers of a style | `style/acceptance.json` in the project: verify's style gate |
| how a step is done, or a tool's default or bug | editbay: owner is that skill or tool |
| one project only | the project's brief; owner `project only` |

**Done when:** each row names exactly one owner.

## 3. Save it where the next video reads it

Make the changes in the first four rows of the table now, in those files, and write the file's name in the row's `applied`
cell. Write each lesson as a rule with a number or an example ("hold step cards until the next step's first word; no empty
frames between steps"), not a mood ("better pacing"). Positive phrasing first; a prohibition only as a guardrail next to its
positive target.

Then keep the rest, the lessons about editbay itself and the scripts written by hand:

```bash
uv run $EB/tools/retro_scan.py PROJECT --save
```

The lessons go into `~/.config/editbay/LESSONS.md`, which `edit_brief.py start` prints at the start of every later video;
the scripts go into `scripts/` beside it. The same lessons are written to `PROJECT/ISSUE.md` as one issue text, and the
command prints the page to file it on.

**Done when:** `retro_scan.py PROJECT` exits 0.

## 4. Prove it and send it

Re-run the step each lesson touched on the same inputs and show the difference (a sheet, a number). For a long step, run
it on the seconds the lesson came from: `hf.py render --window A:B`, or a short cut of the source.

Read `ISSUE.md` once as a stranger would: names, faces and private projects come out, and each lesson says what happened,
with its measurement. Filing it is the creator's choice, since it is public: show them the text and the printed command.

**Done when:** each change has its before and after, and the creator has `ISSUE.md`.

## For editbay's maintainers

With a checkout you can merge to, the lessons about editbay go into the skill or tool itself. If one is mechanical or
checkable and has already been written down once, make it a tool or a gate with a negative control instead of more text.
`retro_scan.py PROJECT --branch retro-SLUG --worktree ../editbay-retro-SLUG` opens a branch with the scripts in it: make
each general (inputs from arguments and the config), give it a test with a planted fault, and name it in the owning skill.
Run `uv run $EB/scripts/validate.py`, merge, and write the commit in each `applied` cell. Detail goes in references, so
SKILL.md stays short. For a step a smaller model should be able to run, do a cold read: give it only the skill and a
one-line request, and let its render pass or fail `verify_report.py`.

## Checklist

- [ ] Feedback, findings, repeats, surprises and scan lines collected with evidence
- [ ] One owner per lesson
- [ ] Own files changed; `retro_scan.py PROJECT --save` run, and the scan exits 0
- [ ] Each change shown before and after; `ISSUE.md` read and handed over
