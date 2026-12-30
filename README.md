# EditBay

Skills and local tools that let a coding agent edit real footage, build motion pieces, narrate in your own voice, and check its own work before you watch it.

[Showcase](https://editbay.uppercut-labs.com) · [Hosted MCP](https://editbay.uppercut-labs.com/mcp) · [Design](docs/DESIGN.md) · [Changelog](CHANGELOG.md)

## Install

```bash
claude plugin marketplace add devin-thomas/editbay
claude plugin install editbay@editbay
```

Then ask for the video you want. `video-director` takes the request, writes a brief from your own sentences, and runs the other skills in order.

Under it is one command, which your agent runs and you can too:

```bash
editbay new my-video --request ask.txt --kind explainer
editbay next my-video     # where it stands, and the one open step
editbay go my-video       # does the steps that are commands, and stops at the one that isn't
editbay shots my-video    # what every shot shows, as text
editbay pass FILE         # did these exact bytes pass every check?
```

A video is delivered once its checks passed on the file that goes out. In Claude Code, an agent that ends its turn on an unchecked file in `deliver/` is sent back to check it. Outside Claude Code, start it as `uv run tools/editbay.py`.

In Codex, link this repository's `skills/` folders into your skills folder. Any other agent can read the same skills from the hosted MCP, which serves the skills and the tools' source as text:

```json
{"mcpServers":{"editbay":{"url":"https://editbay.uppercut-labs.com/mcp"}}}
```

You need [uv](https://docs.astral.sh/uv/), ffmpeg (9 or newer gives lower true peaks), and Node 22 or newer for [HyperFrames](https://github.com/heygen-com/hyperframes), which renders the motion work. It runs on Windows, macOS and Linux. Each tool declares its own dependencies, so `uv run tools/<tool>.py --help` is enough to try one.

## What it does about the usual problems

People who edit with an agent describe the same faults again and again. Each of these has a check that is tested against a planted copy of the fault.

| What goes wrong | What EditBay does |
| --- | --- |
| Words are clipped at the cuts, or dead air is left between them | Cuts snap to pauses in the voice's pitch, and every edge is checked on the sound itself, because a transcript completes a clipped word |
| The picture goes blank or freezes while the voice keeps talking | The whole render is measured, not the first and last frame |
| One fix breaks something else | A change is rendered alone, and every frame outside it is compared with the version you approved |
| Text is gone before anyone can read it | Each text's time on screen is measured in the browser and corrected |
| Captions drift or arrive early | Caption starts are compared with the voice in the finished file |
| The narration skips or changes a word | Every sentence is transcribed and compared, so a missing "never" is caught and "two hundred dollars" matches $200 |
| Cuts drift off the beat when the song slows down | Every tempo section of a song gets its own beat grid |
| A private page or address shows for a few frames | Text is read from the frames at the edges of every covered stretch |
| You ask for something like a reference, and get neither | The reference is measured first, turned into rules, and proved with a 10 to 15 second piece |
| "Done" means nobody looked | One command finds the project's files, runs every check they allow, and prints the verdict |

## Skills

| For | Skill |
| --- | --- |
| Starting or resuming any video | `video-director` |
| Getting footage in, synced and looked at | `footage-intake` |
| A transcript you can cut from | `transcript-reconcile` |
| Removing retakes, fillers and dead air | `rough-cut` |
| Your own narration voice from a recording | `voice-clone` |
| Turning a script into checked narration | `voiceover` |
| Timing visuals to words and beats | `beat-sheet` |
| Building graphics, captions and layouts | `motion-build` |
| Official logos on the word that names them | `branded-logos` |
| Boards and diagrams that build as you speak | `diagram-build-up` |
| Screen recordings, stills and clips with their sources | `broll-sourcing` |
| App, web and game footage | `app-capture` |
| Desktop footage that has to read on a phone | `mobile-readability` |
| Music, effects, ducking and loudness | `sound-bed` |
| Naming shots, moves, lenses and light | `cinematic-grammar` |
| Checking the rendered file | `render-verify` |
| A fresh critic, three rounds at most | `film-critic` |
| Masters, phone copies, captions and a review page | `delivery-pack` |
| Titled thumbnail options | `thumbnail` |
| Clips from long footage, on a schedule | `short-form-clip-pipeline` |
| A style measured from a video you like | `reference-to-style` |
| Styles ready to use | `style-craft-reel`, `style-edit-talks-back`, `style-music-promo`, `style-music-video` |
| A pre-rendered story cutscene for a game | `fmv-cutscene` |
| Putting what a project taught back into the skills | `skill-retro` |

## Set up your machine

Copy [the example configuration](config/config.example.json) to `~/.config/editbay/config.json`. It names your render host, voices, delivery profiles and where finished files go. Credentials stay in your environment, and voices stay in a folder outside every repository. Everything runs locally and free by default; [the provider guide](docs/PROVIDERS.md) lists what each paid service would add.

## Develop

```bash
python3 scripts/validate.py
python3 scripts/check_public.py
bash scripts/run-tests.sh
cd mcp && npm ci && npm run check
```

The tests make their own media. Reusable parts live in [Uppercut Labs' kits](https://kits.uppercut-labs.com) as small Python packages, and the tools here call them.

EditBay is licensed under the [Apache License 2.0](LICENSE).
