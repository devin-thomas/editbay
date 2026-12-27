# Sourcing notes

- **Capture sizes:** a card in a 1920x1080 frame that holds a web page reads best when the page was captured at
  1280 px wide; full-width captures shrink text below phone legibility.
- **Scroll "recordings":** capture the full page, then animate `y` on the image inside a masked card in HyperFrames.
  Timing then follows the beat sheet and never drops frames.
- **Logos:** vector (SVG) from the owner's brand or press page when it exists; record the page URL and the date.
  Use the owner's colours and clear space; do not animate a logo into something it is not.
- **Fonts:** a screenshot taken before the web font arrived shows a fallback face that can break a heading mid-word.
  `assets/fonts_ready.js` waits and fails it. Confirm any layout fault in a second browser before calling the site broken.
- **Media by content:** choose each clip from its contact sheet, not its file name; names drift after re-renders. Write
  what it shows in the ledger's `--shows`.
- **Stock:** keep the licence text or page URL per file; some "free" licences forbid use in endorsements or
  require credit.
- **Generated stills:** keep the prompt, model, seed, and cost in the ledger. Photoreal people and places are the
  highest risk of being mistaken for real: label them.
- **Native asset fidelity:** inspect every generated or stock file at full native resolution before placing it, then
  inspect both rendered ratios. A macro image that looks generic in the edit can still expose visible brand marks such
  as `OLYMPUS` or `CH-2` and must be replaced or explicitly cleared before the ledger gate.
- **Generated clips:** Kling returns 24 fps. Re-encode for seek-safe placement:
  `ffmpeg -i raw.mp4 -an -vf "fps=60" -c:v libx264 -crf 16 -g 1 -keyint_min 1 -bf 0 -pix_fmt yuv420p clip-60.mp4`
  (speed changes, if any, before the fps filter with `setpts`).
- **Downloads:** results from aggregators expire (24 hours to 14 days in their docs): download immediately and hash.
- **A page that blocks capture:** run the capture once more with the documented flags. After a second 403 or challenge
  page, capture the same fact from another primary source: the owner's documentation, press page, repository or filing.
  When the headline itself is the evidence, set it as a sourced card: the exact words, the byline and the address in
  type. Ledger the file that goes on screen, with the address it came from.
- **A canonical page that errors twice:** capture the directly related official documentation page and credit that page on
  screen.
- **Extraction that stalls:** `core-extraction` (or the provider's equivalent) gets two attempts. Then build the shot from
  type checked against the page, or from the owner's mark.
- **Pages full of ads:** typeset the exact headline and byline in a source-labelled card, with the canonical address in
  the ledger and the delivery notes.
