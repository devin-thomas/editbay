# The edit brief

`edit_brief.py start` writes `EDIT.md`; this page says what makes each part good.

## The request table

| # | The creator's words | Delivered by | Build order |
|---|---|---|---|
| 1 | "Make the launch trailer first." | `deliver/trailer-16x9.mp4` | 1 |
| 2 | "Use the arcade recording I sent." | `deliver/trailer-16x9.mp4` @ 0:03-0:11 | 1 |
| 3 | "Then a vertical one for phones." | `deliver/trailer-9x16.mp4` | 2 |
| 4 | "It's for people who played the first one." | `deliver/trailer-16x9.mp4` @ 0:00-0:03 | 1 |

- Copy the words, dictation slips included. Write your reading of an odd word in "The piece".
- The first deliverable the creator names is build order 1, whatever is easiest to make.
- A named method, asset or track is delivered by a file made with it. When it fights back, fix it: read the error, try
  the documented route, make the missing input. If you also like another way, render both and offer the choice.
- A sentence about the audience or the feeling points at the shot that shows it.

## The piece

- **Goal**: what the viewer knows or feels afterwards, in one sentence.
- **Why it matters to them**: what this viewer gains or loses (hours, money, a broken thing, a job they can now do),
  in their words. It gets its own beat in the first third of the video, on screen as well as spoken.
- **Hooks**: three openings that work in the first 3 seconds of a short or the first 30 of a longer video: a bold
  claim, a surprising number, a before and after, a question the viewer already has. Something is on screen at frame one.
- **Watched on**: the device sets the frame. Phone 1080x1920, desktop and TV 1920x1080, an in-feed post 1080x1350.
  Two devices are two layouts sharing footage and sound.
- **Length**: natural, under a ceiling. Tighten dead air and repeats; keep the content. Work backwards from the
  ceiling only when the good material runs past it.
- **Reference**: for a promo, trailer or showcase, name one finished piece this should sit beside. Measure it with
  `reference_report.py` and compare the draft with it side by side.
- **Host has made or used**: for a piece with a person on camera, what they have built, tried or lived. Every
  point they speak rests on one of these. A demo the agent made is shown and captioned by the edit.
- **Direction comes from the material**: the lyrics, the footage and the creator's own words about themselves decide the
  imagery, the setting and the grade.
- **Proof on screen**: the capture, result or document that shows each claim is true. Check a fact once, then state it.

## What a strong request already carries

Single-prompt edits that worked carried these; pull each one out of the request, in the creator's words:
the source and the tool; a style in a few words; the order of work; beats tied to spoken phrases and a place on
screen ("when I name the command, type it out on the right half"); how text stays legible; which words to emphasise;
what may be captured, sourced or generated; the point of the piece; where the face sits; how the result is checked.
A request that is mostly feelings works once each feeling is one of these lines.

## Needs from the creator

| Input | Stand-in in the build now | Where the real one goes |
|---|---|---|
| Final logo | `assets/logo-from-site.svg` | end card, 0:41 |
| Your voice (a 60 s recording and your OK to use it) | `narration/stock.wav`, stock voice | whole narration |
| $4 for one generated aerial | `assets/clips/aerial-3d.mp4`, built in three.js | 0:22-0:25 |

The creator's permission for a voice or a likeness is written here with its date and words. Paid generation is listed
with its price, and starts on their yes.

## Rounds

One entry at the end of every round, newest last. The next session reads the last entry before anything else.

```markdown
### Round 2, 2026-11-04 4:10 PM
- Settled: cold open on the crash (creator: "keep that"); music bed B.
- Settled against: the split-screen intro (creator: "too busy"); 30 fps (stutters on pans).
- Weakest part: 0:31-0:36, the menu capture is soft.
- Open notes: N07 logo size, N09 end card wording.
```
