# Exposure, then the look

A film-print look bends dark footage much harder than bright footage. On one shoot, raw luma 60 (an unlit street at
night) came out at 25 while raw 113 came out at 110: two shots of one song that looked like two videos.

1. **Measure** each shot's median luma over the frames it uses. `performance_cut.py fill` does this and writes `luma`.
2. **Even it out** with `exposure = clip(log2(103 / luma) x 1.4, -0.6, 1.1)` in stops, before the look. `fill` writes this too.
3. **Apply one look** to every clip: a LUT, vignette and grain. In HyperFrames, `data-color-grading` takes the exposure and the LUT
   together. Judge the look on faces first. Keep highlights clean: glow on every light source reads as a filter.
4. **Measure again** inside the letterbox. That shoot's graded shots landed at a median luma of 45 to 100.
   `performance_cut.py verify` compares every shot with the film's median and prints the exposure that brings an outlier back.

A LUT you make yourself is a 33-point `.cube` file. Describe the look as four moves and name it for what it does: how far the shadows
lean (warm brown, teal), where the highlights go (cream, sodium orange), how much saturation stays, and how hard the contrast is.

Two looks in one video work when the song asks for it, such as verses in near monochrome and hooks in full colour. Change on the section's
first downbeat.
