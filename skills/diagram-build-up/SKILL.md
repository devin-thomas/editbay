---
name: diagram-build-up
description: Make a diagram that appears a piece at a time as the narration says each word. Takes an Excalidraw scene, names its pieces, draws one transparent layer per piece, times each piece to the spoken word from a word-timed transcript, composes a 60 fps clip with fade and wipe effects, and verifies it against the finished drawing. Use for boards behind or beside a presenter, explainers that draw a system step by step, and any "show it appearing one element at a time" request.
---

# Diagram build-up

One drawing, many pieces, each arriving on its word. The scene carries anchor words and marks on one topic; the
narration carries the explanation.

Paths: `$EB` is the editbay root (`../..` from this skill's folder). The tool is `uv run $EB/tools/board_build.py`.

## 1. Draw the scene

Any `.excalidraw` file. One topic per board, few words, large enough to read on a phone, and a background rectangle as
the first element (one is added when absent).

Look at it as a still first. This also draws a board that never builds up, for a page or a document:

```bash
uv run $EB/tools/board_build.py render boards/pipeline.excalidraw --out boards/stills
```

`--svg` writes a vector file, `--padding 40` leaves room around it.

**Done when:** the scene holds one topic and its words are short enough to read on a phone.

## 2. Name the pieces

A spec lists the pieces in the order they are said, choosing elements by group, vertical band, box or index, and
naming the word each lands on:

```json
{"slug": "pipeline", "steps": [
  {"name": "upload", "band": [0, 200]},
  {"name": "queue", "groups": ["queue"], "word": "the queue", "effect": "wipe-right"},
  {"name": "result", "box": [800, 200, 1280, 720], "word": "result", "effect": "wipe-up"}]}
```

```bash
uv run $EB/tools/board_build.py steps boards/pipeline.excalidraw boards/pipeline.spec.json boards/out
```

It stops and names any element that is in no step. A redraw keeps the timing of every step whose name is unchanged.

**Done when:** the run writes `<slug>.steps.json` with every element in exactly one step.

## 3. Draw the layers

```bash
uv run $EB/tools/board_build.py export boards/out/pipeline.steps.json --out boards/layers
```

One transparent PNG per step plus the finished still, drawn by Excalidraw in a headless browser (Node required).

Open the still, `boards/layers/pipeline.png`, at 390 px wide; redraw and re-run stages 2 and 3 until it reads.

**Done when:** `boards/layers/pipeline/` holds one PNG per step and the still reads at phone width.

## 4. Time it to the words

Before a recording exists the pieces are evenly spaced. With the narration recorded, take the word times from
[transcript-reconcile](../transcript-reconcile/SKILL.md) and retime; the layers stay as they are.

```bash
uv run $EB/tools/board_build.py retime boards/out/pipeline.steps.json transcript/final.words.json \
  --length <seconds of narration>
```

Each step's `at` becomes the start of its word, in order; a word that is not said is named. Keep `for` short (0.3 to
0.6 s) so a piece is fully in while the word is still being said.

**Done when:** every step's `at` is the time of its word.

## 5. Compose and verify

```bash
uv run $EB/tools/board_build.py compose boards/out/pipeline.steps.json boards/layers/pipeline \
  boards/pipeline-build.mp4 --audio narration.wav
uv run $EB/tools/board_build.py verify boards/out/pipeline.steps.json boards/layers/pipeline boards/pipeline-build.mp4
```

Leave out `--audio` while the timing is even. `verify` fails a video that is stale against its layers or timing, has
the wrong frame count, or does not end on the finished drawing, and prints the compose command to run.

**Done when:** `verify` prints `ok`, and the clip is on its beats in the composition.

## Checklist

- [ ] One topic per board; still reads at phone width
- [ ] Every element in one step; steps in spoken order
- [ ] Retimed to the recording; verify passes
