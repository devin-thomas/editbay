# Default quality bar

A brief can tighten or loosen any line. Every line names how it is measured or that it is judged.

| Bar | Target | Measured by |
|---|---|---|
| Frozen time | ≤ ~1 s per 30 s of regional hold, outside intended end cards and reading holds | `frame_metrics.py` `frozen_per_30s` |
| Longest hold | ≤ ~0.5 s, unless it is a deliberate reading hold on text the viewer needs | `frame_metrics.py` `longest_hold` plus a look at that frame |
| Reading time | every on-screen line is held for at least ~0.3 s per word, and no less than 1 s | contact sheet at 0.2 s around each text entrance |
| First frame | a finished composition, not a bare background or a half-entered word | `frame_metrics.py` `first_frame.edges` > 0.0005, plus a look at frame 0 |
| Contrast | text ≥ 4.5:1 (3:1 for large type) against its rendered background | `qa/REPORT.md`, `hyperframes-check` row |
| Collisions | no text overlapping text, and nothing flying through a line being read | `hf.py check` `content_overlap`, plus dense sheets at transitions |
| Loudness | the delivery profile's `target_lufs` (±1 LU) and `true_peak`, as `brief.md` gives them; effects under the music | `loudness.py --target`, `av_qa.py` clicks |
| Cuts | every scene change on a beat when music-led | `qa/REPORT.md`, `beat-align` row |
| Facts | every number, name, and claim on screen appears in the facts file | critic reads every frame's text against the facts file |
| Sound off | the story reads with no audio | judged: critic watches the sheets without listening first |

## For a promo, showreel, trailer or showcase

An explainer teaches and may be calm; a promo has to hold its own next to the best thing the viewer saw today. `compare.md` has
the numbers for the render and its reference; the critic fills the "Side by side" table.

| Bar | Target | Measured by |
|---|---|---|
| Joins | no more joins between two still pictures than the reference has; fades and hard cuts between static holds read as a slideshow | `compare.md`, "joins between two still pictures", then the cut strips |
| Repeated layouts | no more shots with one arrangement than the reference has; the same label, heading and panel in every scene is explainer grammar | `compare.md`, "shots that repeat a layout" |
| Pace and motion | shot lengths, frozen time and motion energy near the reference's | `compare.md` |
| Material | real captures, objects, footage or artwork in every scene that makes a claim; abstract shapes stand for nothing | the sheets, shot by shot |
| Hero moments | at least one moment built to be remembered, with depth or a camera move | the critic names it with its time |
| Side by side | moment by moment the render holds up next to the reference | the "Side by side" table; losing more rows than it wins is a blocking finding |
