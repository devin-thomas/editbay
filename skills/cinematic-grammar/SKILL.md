---
name: cinematic-grammar
description: Film grammar for motion work. Turns a mood or intent ("uneasy", "triumphant reveal", "intimate") into named shot choices (shot size, camera move, angle, lens, light, color, transition), then into a HyperFrames/GSAP/Three.js recipe or a text-to-video prompt. Use when directing shots, writing a beat sheet's or storyboard's camera column, prompting a video model, or when a cut feels flat and needs a named technique; alongside beat-sheet and motion-build.
---

# Cinematic grammar

A shot is a set of choices, and each choice carries a feeling. Direct by naming them. "Slow push-in, low angle, long
lens, hard side key, cool shadows, match cut out" is buildable and checkable. "Make it cinematic" is neither.

This skill names the shots; `beat-sheet` decides when they land and `motion-build` builds them. HyperFrames' own skills
(`/hyperframes-animation` in particular) hold the build rules the grammar points to; install them with
`uv run $EB/tools/hf.py skills update` when they are missing.

## 1. Intent to choices

Start from what the viewer should *feel* at this beat. Pick one entry per column from
[references/grammar.md](references/grammar.md). The mood map at its top gives starting sets. Keep the set coherent:
one leading move per shot, with the other choices supporting it.

**Done when:** every beat has a one-line shot spec: `size · move · angle · lens · light · color · exit`.

On a music-led piece, cuts land on meaningful hits and shot lengths vary: strong hits (a drop returning, a section or
phrase start, snare, kick, bass entry) carry the cuts, and a list of identical lengths reads as mechanical even when
every cut is on the grid. Get the list from the track (`$EB/tools/beat_grid.py cuts --hits sound/hits.json`, see
`sound-bed`; `$EB` is the editbay root) and give each shot spec its time.

## 2. Choices to output

- **Code (HyperFrames).** Each grammar entry names its build: a GSAP pattern, CSS 3D, or Three.js camera. It points
  to the existing rule in `hyperframes-animation` (`rules/`, `blueprints/`, `transitions/`) when one exists. Build
  from that rule, not from memory. Camera moves in a 2D composition are a transform on a wrapping "camera" layer; the
  content itself stays put. All motion is a function of timeline time.
- **Video model prompt.** Write the order subject → action → shot size and angle → camera move with its speed → lens
  → light → color and grade → mood word. Then add one line of exclusions (for example "no handheld shake, no lens
  flare"). Models follow named bans better than vague style words. Generated footage goes through `broll-sourcing`'s
  ledger, labelled as generated.

**Done when:** each beat has either a build pointer or a prompt, and nothing is described only as a vibe.

## Sources

The vocabulary is standard film grammar, written in our own words. melies.co/cinematic-techniques (424 techniques
with example clips) is a good human reference to *watch*. Its terms forbid scraping or copying, so link to it and
don't lift from it.

## Checklist

- [ ] Each beat's intent named before any shot choice
- [ ] One shot spec per beat, one leading move per shot
- [ ] A build pointer (HyperFrames rule) or a video-model prompt with exclusions for every beat
