---
name: thumbnail
description: Make designed thumbnails for a video, each with a title, for A/B testing. Picks a face frame from the cut, cuts it out, composes headline, portrait and one object from the brand profile, gates portrait, words and object, checks likeness against reference photos, and puts the options on a phone review page. Use when a video needs a thumbnail, when options to test are asked for, when a thumbnail is to be redone, or for a row of named people over one word.
---

# Thumbnail

A thumbnail is a deliverable with its own gates. Words and logos are drawn from text and image files, so spelling and
marks stay exact.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools
run as `uv run $EB/tools/<tool>.py`. Work in `thumbs/` in the project. Brand colours, font, crop, background and
reference photos come from the brand profile's `thumbnail` block:
[references/brand-and-spec.md](references/brand-and-spec.md).

## 1. Choose words, titles and the object

Write at least three options. Each has a title and a headline of 2 to 4 words that adds to it, preferring a line the
creator said. Pick the one object that shows the idea; its words come from the video. Logos are for tools the video
names or shows.

**Done when:** every headline and object phrase traces to a line in the transcript or outline.

## 2. Pick the face

```bash
uv run $EB/tools/thumbnail.py frames TAKE --cuts cut/edl.json --brand BRAND.json --out thumbs/frames
uv run $EB/tools/thumbnail.py frames TAKE --range 101 108 --every 0.25 --brand BRAND.json --out thumbs/tight
uv run $EB/tools/thumbnail.py frames TAKE --grab 103.25 --brand BRAND.json --out thumbs/frame.png
```

Eyes open, a real expression, face to the camera. Look at the hands as a stranger would: a gesture that reads as
something else is framed out. When the creator has approved portraits, start from those.

**Done when:** one picked frame or approved portrait, with natural hands or hands outside the picture.

## 3. Cut out and light

```bash
uv run $EB/tools/hf.py remove-background thumbs/frame.png -o thumbs/frame-cut.png
uv run $EB/tools/cutout.py thumbs/people/*.jpg      # several: shared between the render hosts in your config
```

A relight by an image model is allowed: light and backdrop change while face, pose, hands and expression stay as
captured ([references/person-rules.md](references/person-rules.md)). Cut the relit image out the same way. Read the
face box `[x0, y0, x1, y1]` in the cut-out's own pixels for the spec.

**Done when:** a transparent PNG and its face box.

## 4. Compose and gate

```bash
uv run $EB/tools/thumbnail.py render thumbs/spec.json --out thumbs/out
```

It writes each option at 1280x720 under 2 MB with a 2560x1440 master, `checks.json`, the likeness sheet and
`sheet.jpg` at phone sizes. A FAIL line names the gate and the measured value; change the spec and render again.

**Done when:** the command prints PASS for at least three options.

## 5. Look, then offer

Open `sheet.jpg`: the headline reads and the object is recognisable at the small size. Open each `likeness.jpg`: the
composed face is the same person as the reference photos in every way. Open each full image at every place a `LOOK` line
of `render` names, and for matte fringes, stray fingers and leftovers at the edges. Then put the options up:

```bash
uv run $EB/tools/review_page.py build thumbs/out --out thumbs/review --title "Thumbnail options"
uv run $EB/tools/review_page.py serve thumbs/review
```

When the creator picks, add the files with `deliver.py --asset thumb-a=thumbs/out/a.jpg`. Write any correction into
the brand profile or this skill's references in the same session.

The page asks which titles to test, with nothing picked in advance.

**Done when:** the creator has the page link with every option's title, after your own look at all three views.

## Checklist

- [ ] Three or more options, each titled, words traced to the video
- [ ] Face frame or approved portrait; hands natural or out
- [ ] Relit images compared with the source and reference photos
- [ ] `render` PASS; phone sheet, likeness and full size looked at
- [ ] Options on the review page
