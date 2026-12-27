---
name: mobile-readability
description: Check that screen footage reads on a phone, and fix the shots that do not. Measures the cap height of on-screen text as it lands on the 1080x1920 frame, per shot, flags small text, unreadable narrated words and words under a phone's interface, prints the punch-in that reaches the floor, and writes recapture requests for a phone recording. Use on the cut list and again on the render for every vertical video, for any cut that reuses desktop footage in 9:16, and in wider formats when a web page or app is small on screen.
---

# Mobile readability

A desktop recording shrinks to about a quarter of its width in a 9:16 card, and its text stops reading. Run this on
the cut list before the build, and on the render before review.

Paths: `$EB` is the editbay root (`../..` from this skill's folder). Tools run as `uv run $EB/tools/<tool>.py`.

## 1. List the screen shots

From the cut list, one row per segment whose source is a screen (not the face camera, not a card): shot id, source in
and out, cut in and out, what is on screen (address or app, state), and the words the narration points at.

**Done when:** every screen segment has a row.

## 2. Measure

A screen source that will sit in a card takes the card's width on the 1080 px frame; a render is measured as it is.

```bash
# the source, before the build: a 1024 px screen card, one shot per cut segment, each with its narrated words
uv run $EB/tools/mobile_check.py media/desktop.mp4 --card-width 1024 --shots "41.0:47.5=install command,88:91=Pricing" \
  --sheet qa/phone/desktop.jpg --json qa/phone/desktop.json
# the render, after the build
uv run $EB/tools/mobile_check.py renders/review.mp4 --shots "14.2:23.7=Get started" --sheet qa/phone/render.jpg
```

Then look at the sheets: they show each frame at the size a phone shows it. Read without zooming.

**Done when:** every row has a measured cap height, and its sheet was looked at.

## 3. Decide each flagged shot

The tool flags `small-text` (under 28 px cap height, about 10 pt on a phone), `unread` (the narrated words cannot be
read) and `safe-zone` (narrated words under the phone's interface: keep x 120-888, y 288-1248, and below y 840 keep to
x 800).

| Verdict | When |
|---|---|
| `keep` | the check passes |
| `punch-in` | the tool prints a crop: apply it, and run the check on it |
| `card` | the point is a few words or a number: set them as type in the composition |
| `recapture` | a website with a mobile layout, a tall single column, or text a punch-in cannot reach |

A native desktop app, IDE or terminal is punched in, set as a card, or recorded again at a larger zoom. A page that
needs a sign-in beyond a demo account goes on the list of things asked from the creator before the build.

**Done when:** every row has a verdict.

## 4. Write the recapture requests

`recapture/requests.json`, one entry per shot to record again:

```json
{"requests": [{
  "id": "r1", "shot": "seg-03", "replaces": {"source": "media/desktop.mp4", "in": 312.4, "out": 321.9},
  "cut_time": {"in": 14.2, "out": 23.7}, "reason": ["small-text"],
  "url": "https://example.com/pricing", "state": "signed out", "auth": "none", "appearance": "dark",
  "actions": [{"at": 0.0, "do": "load"},
              {"at": 2.5, "do": "drag", "points": 900, "seconds": 4, "say": "it builds the playlist for you"},
              {"at": 7.0, "do": "tap", "target": "Get started"}],
  "length_s": 11.5, "fps": 60, "placement": "short-screen-card"}]}
```

- Each action lands on the word that names it, timed from the cut, so the new clip drops into the same slot.
- `length_s` is the slot plus a second either side. `fps` is 60, or 24 for a cinematic piece.
- `placement`: `short-screen-card`, `long-insert` (a phone in 16:9, at least 70 % of the frame height) or
  `full-frame`. `auth`: `none`, `demo` or `creator` (they name the account).

Record them with [app-capture](../app-capture/SKILL.md) (web pages in the simulator).

**Done when:** every recapture verdict has an entry and `python -m json.tool recapture/requests.json` parses it.

## 5. Check the new clips on the render

Run step 2 on the render again.

**Done when:** `mobile_check.py` exits 0 on the render.

## Checklist

- [ ] Every screen shot listed with its narrated words
- [ ] Measured on the source and again on the render; sheets looked at
- [ ] Punch-ins, cards and recaptures applied; the render check exits 0
