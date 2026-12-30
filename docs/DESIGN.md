# editbay design

editbay is a suite of agent skills for editing and making videos with a coding agent (Claude Code or Codex).
It packages one method, measured from real runs: **transcribe, cut, plan the beats, build with skills,
verify**, plus two loops that make the suite improve with use: **reference to style** and **feedback into
the skill**. "editbay" is a working name.

## Where it sits

HyperFrames (HeyGen, Apache-2.0) is the render engine and ships its own agent skills: `/hyperframes`
routes creation requests to workflows (`talking-head-recut`, `motion-graphics`, `music-to-video`,
`general-video`, …) and domain skills (`hyperframes-core`, `-animation`, `-keyframes`, `media-use`,
`hyperframes-cli`, …). editbay does not re-teach composition authoring. It owns what those skills leave to
the operator:

| Layer | Owner | Examples |
|---|---|---|
| Direction | editbay | the edit brief, the beat sheet, brand and style precedence, revision rounds |
| Measurement | editbay | transcripts reconciled across models, cut rhythm, beat grids, palettes, face zones, loudness |
| Machines | editbay | GPU host for ASR/TTS, local renders, cookies for downloads, credential names |
| Composition and render | HyperFrames skills | HTML timelines, GSAP, registry blocks, captions, `render` |
| Verification | both | `hf.py check` for the DOM; editbay for the encoded file, the footage, the ear |
| Memory | editbay | style skills from references, retro notes folded back into skills |

## The loop

```
request ──> brief ──> intake ──> transcribe ──> cut ──> lock ──> beat sheet ──> build ──> verify ──> deliver ──> retro
              │                      │                               ▲            ▲           │          │
              │                      └───────── word timings ────────┘            │           │          └──> update the skill
              └── reference video ──> reference-to-style ──> style skill ─────────┤           │
                                                                                  └── notes ──┘  (revision round)
```

`editbay go` (`tools/editbay.py`) walks this loop: it runs the stages that are commands and hands the agent the one that is not.
Whether a file passed, which critic rounds were opened and what was delivered are records the tools write, by the file's sha256, so
a new render opens the check and the delivery again and a report typed by hand opens none. The critic is the exception: its SHIP, or
its last round, ends the rounds, and what the creator asks for afterwards is checked without another one.

Each stage writes files into one project folder, so any stage can be re-entered and any claim checked. The brief is the
creator's own sentences: each names the file that delivers it, the first deliverable they name is built first, and the run
ends when every one of those files exists (`tools/edit_brief.py`). A complete rough version reaches the creator by a
clock time, before any polish, and the cut is locked before graphics are built on it.

## Skills

| Skill | Owns | Main outputs |
|---|---|---|
| `video-director` | Turning a request into a brief, a route, a first draft, and revision rounds, to finished files | `request.md`, `EDIT.md`, `HUMAN_QUEUE.md` |
| `footage-intake` | Getting sources in and looking at them | `media/inventory.json`, contact sheets, 16 kHz WAVs, proxies |
| `transcript-reconcile` | Word-timed transcripts you can trust (multi-pass, glossary, evidence) | `transcript/*.json`, `.words.json`, `.srt`, `.md`, corrections log |
| `rough-cut` | Removing flubs, retakes, dead air, and filler on word boundaries, frame-exact | `cut/edl.json`, `cut.mp4`, `cut.fcpxml`, keep list, `LOCK.json` |
| `voiceover` | Script to checked narration, sentence by sentence | `narration/`, `words.words.json` |
| `voice-clone` | A narration voice from a recording: references, audition, approval, profile | `profile.json`, `audition.html` |
| `beat-sheet` | Anchoring every visual event to a spoken word or a musical beat | `beats/BEATS.md`, `beats.json`, beat grid |
| `cinematic-grammar` | A mood as named shot choices | a shot spec per beat |
| `branded-logos` | Official logos on the word that names them | logo cues |
| `diagram-build-up` | A board or diagram that builds in the order it is spoken | cues, clips |
| `motion-build` | editbay's HyperFrames conventions: overlays that respect the face, legibility, brand tokens | `hf/` project |
| `sound-bed` | Music, SFX, ducking, loudness to target | `sound/mix.wav`, stems, `loudness.json` |
| `app-capture` | Real app footage from a scripted performance | aligned takes |
| `broll-sourcing` | Screen recordings, screenshots, official logos, optional generation, with provenance | `assets/`, `assets/ledger.json` |
| `render-verify` | The verification loop on the rendered file, with evidence and a repair budget | `qa/REPORT.md`, strips, sheets |
| `mobile-readability` | Text and controls that read on a phone | a measured report |
| `film-critic` | A blind second opinion in up to three rounds | `qa/critic/` |
| `delivery-pack` | Masters, phone copies, vertical cut, captions, chapters, review page, manifest | `deliver/`, `review/` |
| `thumbnail` | Thumbnails at platform size, checked small | `thumbs/out/` |
| `short-form-clip-pipeline` | Many short posts from long footage, on a schedule | clips, scoreboard |
| `reference-to-style` | Measuring a reference video and writing a reusable style skill from it | a new `style-*` skill |
| `skill-retro` | Folding feedback and QA findings back into the skills that produced them | `RETRO.md`, skill edits, changelog |

Style skills hold a grammar, a measured breakdown, a planning recipe and acceptance numbers. `reference-to-style` writes
them. Each has a status line with the creator's verdict on its proof piece, because an edit can match a reference's numbers
and still be one the creator dislikes.

| Style | For |
|---|---|
| `style-music-video` | A music video from performance takes, cut on weighted hits |
| `fmv-cutscene` | A pre-rendered story cutscene for a game |
| `style-music-promo` | A product promo, intro, outro or ident on a supplied song |
| `style-craft-reel` | A 12-20 s motion reel around one brand motif |
| `style-edit-talks-back` | A talking head where the edit answers the host |

## Precedence

1. **Brand profile** (hard constraints: palette, fonts, forbidden devices, voice rules). Loudness comes from the delivery
   profile, which the mix, the remux, verification and delivery all read.
2. **Style skill** (grammar learned from references).
3. **The request** (one-off direction).
4. **Agent taste** (fills gaps; named in the plan so the creator can change it).

When a style asks for something the brand forbids (HUD numbers, particles, glitch, orange), the brand wins and the plan
names the replacement device.

## Project folder contract

```
<project>/
  request.md       the creator's messages, word for word
  EDIT.md          brief: each sentence with its file and build order, the piece, hooks, inputs, times, round diary
  outline.md       on-camera pieces: hook, why it matters, key points
  HUMAN_QUEUE.md   a short list of ready-made choices, each prepared so one answer finishes it
  media/           sources (or links to them), proxies, inventory.json, sheets/
  transcript/      reconciled transcript + glossary + corrections log
  cut/             edl.json, KEEP-LIST.md, words.cut.json, cut.mp4, cut.fcpxml, JUMPS.json, LOCK.json, review/
  privacy.txt      words that must never be readable in the video
  beats/           BEATS.md (human), beats.json (machine), grid.json (music-led)
  assets/          ledger.json + images/ clips/ logos/ fonts/
  sound/           music, sfx, mix.wav, mix.wav.loudness.json, mix.wav.stems/
  hf/              HyperFrames project (index.html, compositions/, assets symlinked or copied)
  renders/         draft/, review/, master/
  qa/              REPORT.md + evidence
  review/          notes.json: the creator's notes, each open or done with its evidence
  deliver/         final files, captions, chapters, thumbnails, manifest.json (sha256)
  RETRO.md         what to keep, what to change, which skill it belongs to
```

Media stays out of git; records (briefs, sheets, reports, manifests) go in.

## Configuration

Machine and person-specific facts live in config, never in skills:
`~/.config/editbay/config.json` (user) and optional `<project>/editbay.json` (project override).
See `config/config.example.json`. It names the GPU host (ssh alias, shell, work root, Python),
the credentials file and the variable names each provider reads, the default brand, and delivery profiles.
Brand profiles are JSON (`brands/_template.json`); personal brands live in `~/.config/editbay/brands/`.

## Verification contract

`verify_report.py VIDEO` runs every gate the video has a part for and answers PASS or the faults with their next commands
(`skills/render-verify/references/gates.md`). The agent then looks at every shot and writes what it shows. A repair is proven
to change only its ranges. Every gate has a planted fault in `tests/gates/`. Generated media is labelled as generated.

## Privacy and cost

- `hyperframes snapshot --describe false` always: with a Gemini key in the environment, describe mode sends
  frames to Gemini.
- Telemetry off: `tools/hf.py` turns it off for every call, and sharing a project needs `--allow-upload`.
- Local and free paths come first: procedural SFX and beds, local TTS, own captures. Paid generation (kie.ai, Kling, Veo,
  Suno, ElevenLabs) is a priced choice in `HUMAN_QUEUE.md` beside the free version already in the cut, and starts on the
  creator's yes.

## Portability

Every skill works in Claude Code and Codex: `SKILL.md` (name + description frontmatter) plus
`agents/openai.yaml`. Tools are Python with inline `uv` metadata (`uv run tools/x.py`), so they run the same on
macOS and Windows. Skills name tools by path relative to the plugin root. Every tool, and HyperFrames through
`tools/hf.py`, runs one pinned ffmpeg (`tools/ffpin.py`: env, then config, then the first recent enough on PATH).
