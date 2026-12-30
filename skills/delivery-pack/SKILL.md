---
name: delivery-pack
description: Package a verified edit for delivery and get it in front of the creator. Renders the variants the delivery profile asks for, measures, corrects and verifies each delivered file, and assembles captions, chapters, thumbnail options, per-platform copy and disclosures, and a manifest of how every file was made. Then builds a phone review page and sends size-capped copies where the config says. Use when a video is ready to hand off, review, upload, archive, or cut down for Shorts or Reels, and before any file goes out, including one the creator supplies ("ship this"). Publishing stays the creator's call.
---

# Delivery pack

Deliver files that were measured as delivered, tell the creator which one to watch and where it is, and put it on
their phone.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run
as `uv run $EB/tools/<tool>.py`. Delivery profiles, platforms and destinations come from `editbay.json` in the project
or `~/.config/editbay/config.json` (`$EB/config/config.example.json` shows the shape).

## 1. Check a file that is about to go out

For any file, including one editbay did not make:

```bash
uv run $EB/tools/deliver.py --preflight FILE [--profile shorts] [--words words.json]
```

It prints one line with length, size, frame rate, loudness, music bed, silence at each end and captions, and writes
`<name>.corrected.<ext>` beside the original when loudness, peak, frame rate, frame size or file size are off. Before a
post, a send or anything else that cannot be undone, give the creator that line.

**Done when:** the creator has seen the line, and the file going out is the original with nothing unusual or the
corrected copy.

## 2. Render the variants

- **Master above 1080p:** the same composition at a higher device scale:
  `uv run $EB/tools/hf.py render hf/ --fps 60 --quality delivery --resolution landscape-4k -o renders/master-4k.mp4`.
- **Vertical from a composition:** re-lay it out. Scaffold a second project from the same resolved beat sheet, then
  check and render it:

  ```bash
  uv run $EB/tools/hf_scaffold.py --beats beats/beats.resolved.json --brand BRAND.json --out hf-vertical/ \
    --audio sound/mix.wav --size 1080x1920 --remap left=upper,right=lower
  ```

- **Vertical from a finished master:** same cuts and audio, each shot framed on its subject:
  `faces.py MASTER --json faces.json`, then
  `reframe.py MASTER --size 1080x1920 --faces faces.json -o renders/vertical.mp4`. A shot it names gets an override in
  `shots.json`. Move title blocks as a group by whole bars so each title word lands on its sung or spoken word.
- **Alpha overlays** for another editor: `--format mov` (ProRes 4444).

`renders/` holds exports someone can watch; intermediates go in `work/`.

**Done when:** every variant the profile names exists and `hf.py check` passed on each composition.

## 3. Package

For a project `editbay` runs, `editbay go` does this step and builds the page of step 4, with what `editbay set` was told
(`title`, `summary`, `credit`, `platform`, `words`, `thumbs`, `file.vertical`). By hand:

```bash
uv run $EB/tools/deliver.py --out deliver/ --slug SLUG --file master=renders/master-4k.mp4 \
  --file review=renders/review.mp4 --file vertical=renders/vertical.mp4 \
  --words narration/words.words.json --beats beats/beats.resolved.json [--input master=renders/premaster.mp4] \
  --title "..." --summary "..." --credit "Music: ..." --platform youtube --platform tiktok [--disclosure "..."]
```

It corrects what it can, runs `verify_report.py` on every file no report names by sha256, and stops on a failed gate
with the fix. Captions come from the verified words (`cut/words.cut.json` for footage), from `--captions captions.txt`
(one line per caption) or from the review page's saved on-screen text, in rows of 42 characters. The `fixes`, `keep`
phrases and `numbers` of the burned captions, `beats/captions.json`, apply to these files too. A cloned voice brings its own
disclosure: `narration/narration.json` holds the text and place for each platform, and delivery puts it in the copy
where the place is the description. `--disclosure "..."` is the line for generated media, and goes to the platforms
whose `disclosure` in the config is `"caption"`. `--input` and `--step` record the premaster, overlays and later
commands, so a text change is a re-render. Platform details:
[references/platform-specs.md](references/platform-specs.md).

Offer designed thumbnails with titles through the `thumbnail` skill; `--asset thumb-a=thumbs/out/a.jpg` adds the chosen
ones. `--thumb-at` writes plain frame grabs when a frame is all that is wanted.

**Done when:** `deliver/DELIVERY.md` opens with "Watch this:" and the absolute path, and lists every file.

## 4. Put it on the creator's phone

```bash
uv run $EB/tools/review_page.py build deliver/ --title "..."
uv run $EB/tools/review_page.py serve review/ --port 8765 --allow-host HOSTNAME
uv run $EB/tools/share.py --manifest deliver/manifest.json
```

The page is built and served by `@uppercut-labs/review-page` (Node and `npx`). Each deliverable plays inline, seeks,
goes full screen and takes comments on a moment or a spot in the picture, with drawings. It asks about captions and
removed cuts, with nothing filled in. A running job can show itself with `build ... --now "..." --progress 0.4`.
Put the private network's HTTPS proxy in front of the port and send that link. Each Send lands in `review/notes.json`
(comment id, time, frame, words spoken, still) while `serve` runs (`review_page.py notes review/` otherwise). Look at
each still: it shows what the creator drew.
While npm has no review-page 1.5.0 the page is built with 1.3.0: a note box per file, where a leading `0:12` is the
time, and the earlier cut as its own item.

For the next round, set each handled note to `"state": "done"` with its `evidence`, or give it a `"question"`, render,
package and `build` again: the new cut appears beside the old one as the next version, with those replies. `share.py`
sends copies that fit each destination, smallest first, and prints one line per arrival; a FAIL line comes with its
command, so fix the destination and run that. Posting to a platform waits for the creator's words naming the file and
the channel.

**Done when:** `review_page.py check review/` passes, the link opens, and every destination line says it arrived.

## 5. Hand off and close

Before a file goes anywhere by another way than step 4 (a page of your own, a message, an upload), `editbay pass FILE` exits 0
when these exact bytes passed every check. Reply with the path to watch, its open command, the review link and what arrived where. Call a smaller copy a preview.
Then run `skill-retro`: `uv run $EB/tools/retro_scan.py .` lists the scripts and lessons this project still holds.
Read `review/notes.json` before the next round; each note closes with the evidence that answers it or a question back.

**Done when:** the creator has one file to watch, the link, and the summary; every note is closed and `retro_scan.py .`
exits 0.

## Checklist

- [ ] Every file about to go out has had its preflight line
- [ ] Variants rendered; vertical re-laid out or reframed per shot
- [ ] `deliver.py` passed: corrected, verified, captions and copy checked
- [ ] Review page checked and its link sent; copies arrived
- [ ] Master path and open command given; retro run
