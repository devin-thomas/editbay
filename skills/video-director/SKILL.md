---
name: video-director
description: Entry point for making or editing a video with editbay. Quotes the request sentence by sentence into a brief where each sentence names the file that delivers it, gathers the inputs with working stand-ins, picks the route (talking head, on-camera outline, explainer, short, music video, promo, reel, clip page, 3D scenes), gets a watchable draft out by a clock time, locks the cut before graphics, runs revision rounds from the creator's notes, and ends when every sentence points at a finished file. Use when asked to edit a video, cut and package footage, make a reel, explainer, short, trailer, or motion piece, plan a video to record, change a video already delivered, or "do the whole thing" from a file, URL, or idea.
---

# Video director

Run every video with one command, from the first minute to the delivery:

```bash
editbay go
```

It does each step that is a command (the checks, opening a critic round, the delivery, the review page) and stops at the one
that is yours, with its instructions. Do that step, run it again, and go on until it prints "The video is out". It makes
`deliver/` itself: a file copied there by hand is not delivered. `editbay next` says where the video stands and changes
nothing. A folder it doesn't know yet starts with `editbay new` (step 2). A check can take longer than a shell call may last, so
start it in the background and read its lines; started again, it goes on where it was. The steps below say how to do yours well.

The request is the plan. Every sentence the creator wrote gets a file that delivers it and a place in the build, and
the run ends when all of those files exist.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). `editbay` is
`uv run $EB/tools/editbay.py` where the shell doesn't know the name. Other tools run as `editbay tool <name>` or
`uv run $EB/tools/<name>.py`; `editbay tools WORD` finds one. Machine facts come from
`~/.config/editbay/config.json`. On Windows, or when a step runs over ssh, read [references/windows-and-ssh.md](references/windows-and-ssh.md) first.

## 1. Start or resume

```bash
uv run $EB/tools/version_check.py
```

It exits 1 when this copy is old: run the update command it prints, and use the newer `$EB` it names for this session.

Resuming a project: run `editbay next`, and read the last entry under `## Rounds` in `EDIT.md`, before touching
anything. Settled choices stay settled; continue from the open notes. A change to a video the creator has already
seen goes to step 7.

**Done when:** the newest copy is in use, and on a resume you have said in one line where the last round ended.

## 2. Write the brief

```bash
editbay new DIR --kind music|promo|explainer|talk --title "..." --watched-on phone
```

`DIR/request.md` holds the creator's messages word for word (`--request FILE` copies them there). When every picture comes out
of a game engine or a 3D renderer, add `--picture rendered`. The brief gets one row per sentence. Fill each row with the file
(or file and shot) that delivers it and its place in the build. The first deliverable the creator names is built first. Methods, assets and tracks they name are rows too: the
file in that row is made with the thing they named. Then fill the piece, three hooks, and why it matters to the
viewer ([references/edit-brief.md](references/edit-brief.md)). Where the video is watched sets the aspect. Length is
natural, under a ceiling. When a new message arrives, add it to `request.md` and run `editbay go`: it gives each new
sentence its row.

**Done when:** `editbay next` shows the brief as done.

## 3. Gather the inputs

Read the whole plan and list everything it needs from the creator under `## Needs from the creator`, once: final
logo, footage, a track, a voice recording and permission to use the voice, an account, a budget for a paid
generation. Make a working stand-in for each (a free or local version, a stock voice, a capture you can take now) and
build with it. Send the list in one message. Swap each real input in when it lands.

**Done when:** every row has a stand-in in the build, and the creator has the list.

## 4. Route

Pick the chain from [references/routes.md](references/routes.md) and write it into `EDIT.md` with the machine for each
step (docs/PROVIDERS.md, "Which machine does what"). Work handed to another agent or machine goes with
[references/delegated-runs.md](references/delegated-runs.md). A long unattended run gets a goal condition:
[references/goal-conditions.md](references/goal-conditions.md).

**Done when:** the chain, the machines and the finish line are in `EDIT.md`.

## 5. First draft

Get a complete, watchable version to the creator by the first-draft time: every section in place, real sound, stand-ins
where needed, a fast render. Send it before any polish, critic round or master render. Then build the graphics
on a settled cut: when the piece has footage or narration, lock it with `cut_plan.py --lock` once the words and their
order are right, so beats, captions and graphics are all built on the same cut.

**Done when:** the draft was sent before its clock time, and `cut/LOCK.json` exists for a piece with a cut.

## 6. Build and check

Run the chain, one skill at a time, each to its **Done when**. At every **Done when**, and before any step longer than
ten minutes, post one line: what is finished (with its path or link), what is running, and the clock time it
should finish. For a batch, give done + running + queued + needs a fix, adding up to the total.

Run slow jobs (narration, transcription, renders) in the background while the next step is planned. In collaborative
mode show the outline or `BEATS.md`, the locked cut, and the draft as they are ready, and carry on building the parts
the answer won't change.

- **Renders.** Three full renders is the plan: draft, repaired, final. Check single moments with excerpts, which are
  quick and don't count.
- **Critic.** `editbay go` opens a `film-critic` round once the checks pass, up to three. A reproduced defect is fixed; a
  matter of taste becomes a ready-made choice.
- **Choices.** `HUMAN_QUEUE.md` is a short list of choices prepared to the last step: the two openings are both
  rendered, the post is drafted and loaded, the paid clip has its price beside the free one already in the cut. One
  answer finishes each. Your recommended option is in the build meanwhile.

**Done when:** `editbay next` shows the check and the critic as done for the file that will be delivered.

## 7. Revision round

Notes on a version the creator has watched follow [references/revision-round.md](references/revision-round.md): list
what stays, find every instance of each fault they name, send short excerpts of the changed moments, then one full
render, compared with the last one by `render_diff.py`. End the round with its entry under `## Rounds`.

**Done when:** every note is closed with its evidence, and everything outside the changed moments matches the
version the creator approved.

## 8. Deliver and close

At the delivery time the creator gets the best complete version. Name what the delivery needs once
(`editbay set summary="..." platform=youtube file.vertical=renders/vertical.mp4`) and run `editbay go`: it packages, builds
the page, and names each row of the brief that has no file yet. Freeze the master while it does. Send the folder with one
line per sentence of the request: the file, and the moment that answers it. Then run skill-retro.

**Done when:** `editbay go` prints "The video is out", the creator has the files, and `retro_scan.py` exits 0 for this
project.

## Checklist

- [ ] Newest editbay in use; last round read on a resume
- [ ] Every sentence of the request has a file and a build order; the first deliverable named is built first
- [ ] Frame from the viewing device; three hooks; why it matters
- [ ] Every input the creator owes has a stand-in in the build
- [ ] Watchable draft sent by its clock time; cut locked before graphics
- [ ] A post at every Done when
- [ ] `editbay go` prints "The video is out"
