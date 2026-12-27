# beats.json

```json
{
  "timeline": "cut",
  "words": "../cut/words.cut.json",
  "grid": null,
  "faces": "../media/talk.faces.json",
  "fps": 60, "duration": 42.0, "min_read": 2.5, "size": "1920x1080",
  "sources": {
    "release": {"says": "Anthropic released Fable 5.1 today", "from": "https://example.com/news/fable-5-1", "checked": "2026-12-20"}
  },
  "composition": "index.html",
  "mode": "open",
  "cues": [
    {"id": "C01", "anchor": "Fable 5.1", "occurrence": 1, "offset": -0.15, "hold": 2.6,
     "kind": "side-card", "zone": "left", "enter": "slide-from-left", "exit": "fade",
     "content": {"title": "Fable 5.1", "subtitle": "Anthropic", "icon": "../assets/logos/anthropic.svg"},
     "source": "release", "treatment": "solid card behind icon and text", "sfx": "whoosh-short",
     "why": "he points to his left as he says it"},
    {"id": "C02", "anchor": "best outputs ever", "until": "ever", "kind": "word-highlight", "zone": "bottom",
     "why": "the claim of the video; highlight each word as it is said"},
    {"id": "C03", "beat": 16, "hold_beats": 4, "kind": "title", "zone": "center", "content": {"title": "Ship it"},
     "why": "the drop"},
    {"id": "C04", "anchor": "screen recording", "hold": 3.0, "kind": "image-panel", "zone": "right",
     "content": {"src": "../assets/clips/repo-scroll.mp4", "label": "screen recording"}, "origin": "agent",
     "why": "prove the claim on screen while it is said"}
  ]
}
```

Every path in the sheet is read from the folder the sheet is in.

`planned` (top level) lists facts of the edit that the checks read, in seconds on the render's clock: ranges
`{"kind": "hold" | "black" | "fade" | "blank" | "silence" | "flicker" | "stepped" | "takeover", "from": 38.0, "to": 42.5}` and
moments `{"kind": "flash" | "insert" | "punch" | "seamless", "at": 4.2, "id": "snare 1"}`. A moment is checked in the render.

Fields: `anchor` (phrase), `occurrence` (Nth; needed when the phrase is said more than once), `offset` (seconds; negative lands the entrance just before
the word), `hold` or `until` (+ `tail`), `hold_min` (the least time up, whatever ends the cue), `beat` + `hold_beats`
(music), `gesture` (a movement in the footage), `at` (absolute, last resort), `zone`,
`kind`, `content`, `enter`, `exit`, `treatment`, `sfx`, `why`, `origin` (`agent` for unrequested additions),
`source`, `status`, `role` (`cta` or `ident`: a card that needs 5 s),
`flash` (a hit of one to three words, 0.2 s or more), `cover_face` (deliberate takeover), `selector` (DOM id when not `#<id>`).

Sheet keys beside `cues`: `sources`, `size` or `profile` (a delivery profile; portrait pieces get the gap check),
`max_gap`, `edl` (the words are on the source's clock; this cut list places them), `retired_claims` (wording that was
corrected: it is searched for in every cue and in the voice).

## Sources

`"source"` is a key of `sources`, an entry itself, or a list of either. `says` is the source's exact words and `from` its
link, or a file in the project, which must then contain those words. The check reads every number and proper name in the
cue, custom HTML included: "80x" fails against "up to 8x faster", and so does "8x" without its "up to". Numbers that
count the piece's own steps ("Step 2", "3. Send it") need none. `text_check.py --beats` applies the same rule to the
built page.

## Kinds with their own content

| Kind | Content |
|---|---|
| `lift` | `crop` [x0, y0, x1, y1] in fractions of the footage, `width` of the frame: that part, large, in sync. `src` when it is not the base footage |
| `now-playing` | `title`, `artist`, `src` (cover), `tuck_on` (a spoken phrase): the credit enters large and shrinks into its corner on that phrase |
| `image-panel` | `src`, `label`; `"fill": "loop"` repeats a short clip; `key_second` on the cue puts a moment of the clip on the anchor word |
| `punch-in` | none: `at`, `hold` and `scale` (1.12 unless set) on the cue. The base footage is that much larger from `at` for `hold` seconds, which hides the jump at a join. Both ends are a change, so each can sit on a jump. `cut/JUMPS.json` has the cues for every jump, to paste as they are, and `jump_cover.py --fix` writes the ones a sheet still lacks |
| `cover` | `src`: a clip or picture over the whole frame, in and out on a cut. It takes the place of the punch-ins where jumps come less than 3 s apart |
| `custom` | `html`, `js` with `S` and `E` bound to the cue's start and end, `raw` for a scene that owns its entrance |

A punch-in: `{"id": "J1", "kind": "punch-in", "at": 13.1, "hold": 2.65, "scale": 1.12}`.

A gesture cue: `{"id": "C07", "gesture": {"file": "../media/bob.gestures.json", "kind": "lowest", "n": 1}, "hold": 1.2,
"kind": "custom", ...}`. With a grid the check prints how many frames the gesture sits from the nearest beat.

## OPEN-LOOPS.json

Curiosity is a timing obligation, not a vague note. Keep `beats/OPEN-LOOPS.json` beside the beat sheet:

```json
{
  "loops": [
    {"id": "L01", "question": "Why did the merchant block the agent?", "setup_time": 4.2, "payoff_time": 19.6}
  ]
}
```

`beats_check.py --open-loops beats/OPEN-LOOPS.json` fails a missing or non-numeric setup/payoff, a time outside the
piece, and any payoff at two seconds or less after its setup. Keep the question short enough to review against the
opening and name the beat that pays it off in the adjacent cue's `why`.

Beat anchors use the reconciled lexical form. If ASR splits a compound, use the joined token (`Large-scale`, not a
separate `Large`/`-scale` display) after transcript reconciliation so beat timing and captions agree.

The open-loop contract is adapted from `nateherkai/hyperframes-student-kit` (`.claude/skills/short-form-edit/`), under
its MIT license and pipeline-use permission. Preserve that attribution when reusing the wording or checker rule.

## Timing habits that read well

- Entrances land 0.1-0.2 s before the anchor word: the eye arrives as the ear does.
- Hold text 0.3 s a word and never under 1 s; the brand's read time (2-2.5 s) suits a short line. A card with a name and
  contact details needs 5 s: at 2.5 s a creator asked for double.
- Exits happen on a pause or on the next anchor, not mid-word.
- One idea on screen at a time; a second element may support the first, a third competes. Space entrances a second apart.
- A picture that comes back needs a word that calls it back; otherwise hold the first one.
- One still under more than 30 s of talk gets revealed in steps.
- Cards live beside the face, never on it: the face is the reason people watch a talking head.
- On music: chapter changes on downbeats, hard cuts on beats or half-beats, a pre-drop gap (music ducked for half a
  beat) before the biggest hit, and the densest flurry just before the final resolve.
