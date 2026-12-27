---
name: fmv-cutscene
description: Make a pre-rendered story cutscene (FMV) for a game, from the story to the video file playing inside the game. Writes the story and three treatments, tests them on blind viewers as silent animatics, blocks the winner in one 3D set, finishes the hardest shot first, then the whole film, its sound and its encodes. Use for a game's opening, ending, boss introduction or story cutscene rendered ahead of time, for replacing an in-engine scene with a better-looking film, and when an existing cutscene looks polished but does not make sense or does not feel real.
---

# FMV cutscene

A cutscene tells one story to someone who already has the game running, then puts them back in the game. Its first test
is whether a stranger with the sound off can say what happened and why.

Work from the story to the pictures. Copying the cameras of an in-engine scene and rendering straight away hides story
faults until the film is finished, when each one costs a new render. The creator approves the story, the blocked film and
one finished shot before the rest is built. Numbers in this skill were measured on a 42-second opening of 18 shots; the
examples use a sample story about a lighthouse keeper, told in
[references/story-and-shots.md](references/story-and-shots.md).

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). `$FMV` is
this skill's folder. Work in `<project>/fmv/`.

## Inputs

The premise in the creator's words; the game's hero, props and enemies as models or a model sheet; the score, or its
length and hits; the screen that follows the cutscene; every machine and picture shape it plays on. Take what the game
already has before making anything.

## 1. Write down what the game fixes

Length, picture shape, smallest size it is seen at, frame rate, text rules, the hero's and effects' key colours, the
score's hits, and what the player sees next. Read the length and hits from the game's code and the score. Everything else
is free, including the cameras of any scene being replaced.

**Done when:** `fmv/FIXED.md` lists each value with the file or the creator's sentence it came from.

## 2. Story and three treatments

Write the story in one paragraph: who, what they face, the one thing they do and why, what it costs, where they go. Then
three treatments with different reasons for the central act, each on [assets/treatment.md](assets/treatment.md). Judge
them by [references/story-and-shots.md](references/story-and-shots.md).

**Done when:** each treatment says in one sentence why the hero acts, and that sentence is visible in a named shot.

## 3. Animatics and the story test

Draw one picture a shot, fill a `shots.json` per treatment ([assets/shots.json](assets/shots.json)), and cut each to the
score. Cut the film being replaced the same way, so it is judged on the same terms.

```bash
uv run $FMV/scripts/fmv_animatic.py fmv/a/shots.json --out fmv/a/out
```

It writes `animatic.mp4` and numbered viewer sheets, and exits 1 with the fix when a cut just misses a hit, a shot is too
short to read or a picture has the wrong shape. Run the blind test in [references/story-test.md](references/story-test.md)
on the sheets. Put the animatics, the answers word for word and your pick on one page for the creator.

**Done when:** every version has two viewers' scored answers, and the creator has chosen one.

## 4. Block it in 3D and freeze the shot list

Build the whole film from plain shapes in one set, with real distances, one copy of each prop and one hero. Staging lives in
one file of plain numbers with tests beside it. Then paint a target picture over a frame of each important shot
([assets/look-sheet.md](assets/look-sheet.md)). Method and checks:
[references/blocking-and-look.md](references/blocking-and-look.md).

Run the story test again on the blocked film: `uv run $FMV/scripts/fmv_animatic.py fmv/shots.json --out fmv/viewers
--film blocked.mp4`.

**Done when:** the staging tests and the story test pass, the creator approves the blocked film in motion, and the shot
starts are frozen in a test.

## 5. Finish the hardest shot first

Pick the shot where a fault has nowhere to hide: usually a hand on a prop, a face, or a body in cloth. Take it to final
quality with sound, show it to a specialist reviewer who has never seen it, then to the creator.
[references/finishing.md](references/finishing.md) covers contact, bodies, effects, light and how to diagnose "it doesn't
look real".

**Done when:** the creator has approved that shot, and its rules (contact, reach, no tearing) run as tests.

## 6. Finish the film

Split by part (near set, far set, effects, creatures, hero, air and sound), one owner per file, all against the frozen staging and
the look sheet. Every value is a function of film time, so any frame renders alone. Watch the whole film small and in
motion with sound before the first full render. Mix with `sound-bed`: effects follow the new pictures, hits stay on the
score's marks.

**Done when:** all shots are finished in one film, and the whole film has been watched in motion at the smallest size it
plays at.

## 7. Review

Run `render-verify` with its jitter gate on the encoded file, at the final motion-blur setting. Then two rounds of
`film-critic` with the cutscene bar in [references/finishing.md](references/finishing.md), and the story test on the
finished film. Review the version players get: same crop, same size. Then the creator watches it, and each of their notes
becomes a staging change with a test.

**Done when:** no reproduced P0 is open, the story test holds, and the creator has seen the film.

## 8. Put it in the game

Make a viewing master and a lossless game master, encode for each machine, and play each from power-on to the next screen.
Settings and what to measure: [references/delivery.md](references/delivery.md).

**Done when:** on every machine the game shows every picture of the film on time, sound stays with picture, skipping lands
in the same state as watching, and the next screen appears.

## Numbers to plan with

Measured on one opening (42.0 s, 18 shots, one GPU workstation, agents building).

| What | Measured |
| --- | --- |
| Shot length | 0.97 to 4.0 s, mean 2.33. A slower 12-shot cut ran 0.83 to 7.2 s, mean 3.5 |
| Three treatments, animatics and story test | 26 minutes |
| Blocked film, two test rounds, 12 painted targets | 58 minutes |
| Hardest shot, to approval quality | 3 h 20 min, rebuilt once after review |
| The other 17 shots, two reviews, first machine booted | 3 h 3 min |
| Restaging one action in the finished film | 55 minutes, no cut moved |
| Full-quality render, 1,008 frames at 1440x1080 | 7 minutes |

## Checklist

- [ ] The hero's reason is one sentence and one visible shot
- [ ] Animatics tested blind before any 3D; the replaced film tested beside them
- [ ] One 3D set, staging tests green, shot starts frozen
- [ ] Hardest shot approved before the rest was built
- [ ] Watched in motion, at the smallest size, in the crop players get
- [ ] Played inside the game on every machine, every picture counted
