# Brand block and spec

## Brand profile

The thumbnail reads `palette.text`, `palette.background`, `palette.accent` and this block, with paths relative to the
profile:

```json
"thumbnail": {
  "font": "fonts/Display-Black.ttf",
  "background": "thumbs/stage.png",
  "crop": "900:800:510:280",
  "portraits": ["photos/reference-front.jpg", "photos/reference-side.jpg"]
}
```

`crop` frames the presenter in the take (`w:h:x:y`). `portraits` are photos of the person the likeness sheet compares
against. Without a font, a system bold is used.

## Spec

```json
{
  "brand": "../brand.json",
  "options": [
    {"id": "a", "title": "Stop repeating yourself to your agent",
     "headline": ["MAKE IT", "A SKILL"],
     "portrait": "frame-cut.png", "portrait_face": [170, 40, 430, 360], "portrait_side": "right",
     "object": {"text": "SKILL.md", "lines": ["say it once"]},
     "background": "stage.png", "brightness": 0.62, "blur": 2}
  ]
}
```

Optional: `headline_size`, `headline_left`, `headline_top`, `face_height` (share of the frame, 0.5), `face_top`, and
`object.box` `[x, y, width]`. The canvas is 1280x720.

## A row of named people

```json
{"id": "l", "title": "...", "layout": "lineup", "headline": ["BEST."], "headline_width": 1000, "baseline": 620,
 "background": "#050507",
 "people": [{"image": "one-cut.png", "head": [210, 30, 520, 420], "head_height": 335, "center": 180, "top": 90,
             "glow": "#44aaff", "z": 1}]}
```

`head` is hair top to chin in the cut-out's pixels. Four people fit at about 335 tall. Put the middle people in front
(`z`) and people who look sideways on the outside, facing in. Use a real photo of each person with nothing in their
hands.

## Gates

| Gate | Passes when |
|---|---|
| `headline_words` | 4 words at most |
| `headline_cap_height` | capitals at least 14% of the frame height |
| `headline_inside_frame`, `headline_contrast` | 24 px from the sides; 4.5:1 against what is behind |
| `headline_clear_of_face`, `object_clear_of_face_and_words` | no overlap |
| `duration_badge_clear` | the lower right corner is empty of words and object |
| `portrait_cut_out`, `portrait_face_size`, `portrait_source_pixels` | transparent; face 35% of the frame or more; 180 px or more in the source |
| `faces_apart`, `faces_inside_frame` | lineup faces neither overlap nor leave the frame |
| set | 3 or more options, each with its own title of 100 characters at most |
