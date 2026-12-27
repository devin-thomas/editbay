---
name: branded-logos
description: "Brand logos that pop up on screen the moment the speaker says the name: Claude, Claude Code, ChatGPT, Codex, Gemini, Google, Antigravity, Grok Build, Cursor, Cloudflare, GitHub and the rest of the registry. Reads word timings, stacks names said close together into one row, and writes a HyperFrames track with the official marks unchanged; also finds brand names on boards, tables, cards and diagrams that have no logo, and places the logos in Excalidraw scenes. Use when a talking-head video, short, explainer or demo names products or companies and the viewer should see each logo as it is said, or when asked for brand logos, logo pops, product marks or 'show the logo when I say it'; after transcript-reconcile or rough-cut, before render-verify."
---

# Branded logos

A spoken product name is easy to miss. The same name with its logo on screen is easy to read and remember. This
skill puts each brand's official mark on screen on the word that names it, on a plate with the name under it, and
keeps the mark exactly as its owner drew it.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools
run as `uv run $EB/tools/<tool>.py`. editbay ships no logo files: they stay with their owners, and you point the tool
at a folder of official marks ([references/logo-sources.md](references/logo-sources.md)).

## 1. Get word timings with the names spelled right

Use the timings the build will play: `transcript/final.words.json` from transcript-reconcile, or `cut/words.cut.json`
after rough-cut. Transcription mangles brand names ("codecs" for Codex, "cloud code" for Claude Code, "chat gpt"),
so fix them in the transcript glossary first. The registry's aliases catch the common spoken forms, but a name the
captions spell wrong will still be wrong under the logo.

**Done when:** every brand the speaker names is spelled right in the words file.

## 2. Plan and read the cue table

```bash
uv run $EB/tools/brand_logos.py --words transcript/final.words.json --project hf/ --check
```

`--check` writes nothing and prints every mention with what happens to it: a new row, added to a row, or skipped
(and why). How it plans:

- **Longest name wins.** "Claude Code" shows the Claude Code mark, not Claude.
- **Rows.** Names said within `--gap` (4 s) of each other share a row, up to four, each entering on its own word, so
  "ChatGPT, Claude, Gemini" builds left to right as it is said. A row stays `--hold` (1.6 s) after its last name,
  at least `--min-dur` (2.2 s), and leaves before the next row enters.
- **Repeats.** A brand pops again only after `--cooldown` (20 s).
- **Common words.** An alias that is also an ordinary word is listed in the brand's `common_aliases` ("go",
  "make", "render", "shorts", "meta", "steam", "smash", "devin"), or the whole brand is `common_word` (cursor,
  neon, apple, the model tiers). Those mentions are skipped unless you pass `--allow <id>`; the brand's other
  aliases ("golang", "make.com", "youtube shorts") always show. Allow a brand only for a video that means it.

Read every line against the sentence. Skip a mention that names a folder, a file or something else that isn't the
product (`--skip "video folder"`). A brand or alias only this video needs goes in a project file passed with `--extra
brands-extra.json`, which every mode reads; one that will come up again goes in the registry.

Then look at the picture at each cue and tell the tool what it shows: `--shown 3-20=chatgpt --shown 20-31=none`. The
table's "on screen" column fills in and marks a name said over another product. A comparison is fine as it is; a slip
of the tongue gets `--slip 12.40=chatgpt`, which shows the product that is really there, labelled "On screen: ChatGPT".

**Done when:** the table shows a logo for every product the speaker means and none for anything else, and its "on
screen" column is filled for every cue.

## 3. Place the row

The default row sits inside the delivery profile's safe zone, just above captions that start near y 1000 on a
1080x1920 short. Move it with `--box x,y,w,h` so it clears the face (render-verify's
face-clear sidecar), the captions and any card or lower third on screen at the same time. Check `BEATS.md` or the
project's cue list for overlaps; where a card owns the row's space for a stretch, skip mentions in it with
`--avoid START-END` (seconds). For 16:9, size the plates with `--tile` and keep the row inside the title-safe area.

**Done when:** no row overlaps a face, a caption or another card at any moment it is on screen.

## 4. Generate and mount

Run the same command without `--check`. It copies each mark unedited into `assets/logos/`, writes
`compositions/logos.html` (one clip per row, its own paused timeline `logos`), `LOGOS.md` (the cue table) and
`logos.json` (the rows). Paste the printed mount line into the root `index.html` on a free track above the video
and below the captions. The marks sit on white plates because most are drawn for light backgrounds; a brand whose
only mark is white (start.gg, GOG, some game titles) sets `"plate"` in the registry and gets a dark plate. Change
the default with `--plate` only to a color each mark's guidelines allow.

The same logo library serves thumbnails: its `catalog.json` lists each brand's color mark, black and white
versions, wordmarks, 2048 px transparent PNGs and brand color ([references/logo-sources.md](references/logo-sources.md)).

**Done when:** `hf.py check hf/` passes with the logos track mounted.

## 5. Boards, cards and diagrams

A product name written on screen gets its logo beside it too, spoken or not.

- `brand_logos.py --check-screen hf/ [--extra ...]` reads the composition's own text and lists each brand name whose row
  or card has no logo of it, with the image tag to add. Captions are left to the spoken track.
- `brand_logos.py --scene board.excalidraw [--extra ...]` puts each brand's mark in front of the labels that start with
  its name, moves the label over, and uses the white version of a black mark on a dark board. Running it again adds
  nothing twice. A name that is also an ordinary word ("Medium" for a size) is printed and left as it is; `--allow medium`
  marks it where it means the brand, and `--only ID ...` keeps to the brands you name.

**Done when:** `--check-screen` lists nothing, and each diagram has been looked at once after the logos went in.

## 6. Verify

Snapshot each row half a second after its last logo enters (`uv run $EB/tools/hf.py snapshot hf/ --at t1,t2,...`,
times from `LOGOS.md`).
Compare each mark with its source file: same silhouette and colors, nothing clipped by the plate or a parent, no
added rounding, mask or crop. Then run render-verify on the render.

**Done when:** every row has a snapshot, every mark matches its source, and render-verify passes.

## Rules

- Official marks only, from the owner's press kit or a licensed set that copies them unedited. Never draw, trace
  or recolor a mark. A brand with no mark in the library gets no logo; add the file first.
- Keep each mark's geometry: `object-fit: contain`, no border-radius, clip-path, mask or crop on the image. Only the
  plate behind it is rounded.
- A logo identifies a product the speaker names. It never implies a sponsorship, partnership or connection.
- Record where each mark came from in the project (`LOGOS.md` and the library's credits).

## Checklist

- [ ] Brand names spelled right in the words file
- [ ] `--check` table read; folder names and common words handled; "on screen" filled for every cue
- [ ] `--check-screen` lists nothing; diagrams have their logos
- [ ] Row box clears faces, captions and cards
- [ ] Logos track mounted; `hf.py check hf/` passes
- [ ] Snapshot per row; marks match their sources
