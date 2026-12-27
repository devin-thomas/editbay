---
name: voice-clone
description: Make a reusable narration voice from a short recording of the speaker, on this machine and free of API cost. Installs a pinned Qwen3-TTS worker (NVIDIA GPU, Apple silicon or another machine over ssh), measures and cuts the recording into hashed references, auditions them on one level-matched listening page, records the speaker's choice in a voice profile, and proves the voice runs. Use when someone wants to clone their voice, narrate in their own voice, set up or repair a voice profile, compare voice references or settings, or move a voice to another machine. For narrating a script with any voice, use voiceover.
---

# Voice clone

A voice is made once per person. The result is a folder and one config entry, and `voiceover` narrates every script with
it from then on. The model reads a reference recording and its transcript each time it speaks; nothing is trained.

It starts from three things: a recording of the speaker, the exact words said in it, and the profile's facts (whose voice
it is, who approved its use, when, and for which projects). The voice store is private: it lives outside every repository,
in `~/.config/editbay/voices` unless the config's `tts.store` names another folder.

Paths: `$EB` is the editbay root, the folder holding `skills/` and `tools/` (`../..` from this skill's folder). Tools run
as `uv run $EB/tools/<tool>.py`. `NAME` is the voice's id, such as `creator-voice`.

## 1. Install the worker

```bash
uv run $EB/tools/voice_profile.py setup      # locked environment for this machine, then the pinned model (about 5 GB)
```

| Machine | Route |
| --- | --- |
| Windows or Linux with an NVIDIA GPU, about 6 GB of its memory free | runs here on CUDA |
| Apple silicon Mac | runs here on Metal |
| another machine has the GPU | run `setup` there; step 5 configures it with `--host ALIAS` |
| a CPU alone | runs here in float32, slowly: good for a few lines |

The worker prints the device it picked. Timings and fixes: [references/worker.md](references/worker.md).

**Done when:** `setup` prints the Python and the checkpoint folder.

## 2. Record

Give the speaker [references/recording-card.md](references/recording-card.md) on their phone: four short passages, how
to record them, and what to send. While you wait, a stock voice (`voiceover.py --engine hyperframes`, or `say` on a Mac)
gives the edit its draft timing; the cloned takes replace it sentence by sentence.

Put the files (WAV, or a phone's lossless m4a) in one folder. They stay byte for byte as recorded.

```bash
uv run $EB/tools/voice_refs.py measure neutral.wav
```

It prints loudness, noise floor, hum, clipped samples, pauses, and a cut near 5 s and 11 s. A recording is ready with 0
clipped samples, no hum and a noise floor 30 dB under its loudness; otherwise the card says what to change.

**Done when:** at least the neutral passage measures ready.

## 3. Cut the references

Transcribe the recording (`transcript-reconcile`), correct it to what was said, and copy
[assets/references.example.json](assets/references.example.json) beside the WAVs. Fill in two references from the
suggested cuts, about 5 s and about 11 s, with exactly the words inside each.

```bash
uv run $EB/tools/voice_refs.py cut references.json --store ~/.config/editbay/voices
```

Each reference gets a 10 ms fade and one gain toward -24 LUFS under a -1 dBFS peak, a transcript and SHA-256 hashes. The
recordings are copied to `raw/`, so the same command rebuilds everything. Longer references cost audition time and read
faster ([references/reference-length.md](references/reference-length.md)).

**Done when:** `cut` prints both references, each with its length and gain.

## 4. Write the profile

```bash
uv run $EB/tools/voice_profile.py init --id NAME --reference ref-long \
  --speaker "Whose voice" --approved-by "Who approved its use" --approved-on YYYY-MM-DD --project "What it is for"
```

**Done when:** it prints the speaker, the approver and the date.

## 5. Configure and prove it

```bash
uv run $EB/tools/voice_profile.py config NAME --write      # --host ALIAS --shell pwsh|bash when another machine has the GPU
uv run $EB/tools/voice_profile.py check NAME
```

`check` loads no model. It prints one line per link of the chain (config, Python, packages, worker, checkpoint revision,
reference hashes, lock folder, the speaker's facts and choice) and, beside anything missing, the command that supplies
it. For a voice on another machine, copy its store folder to `~/.config/editbay/voices` there first.

**Done when:** every line except `choice` says ok.

## 6. Audition

```bash
uv run $EB/tools/voice_audition.py run --voice NAME        # 2 references x 6 lines x 2 seeds, about 5 minutes of speech
uv run $EB/tools/voice_audition.py check STORE/NAME/audition
uv run $EB/tools/voice_audition.py page STORE/NAME/audition
```

`run` continues where it stopped. `check` prints wrong words and mean pace per candidate. `page` writes one HTML file: the
speaker's recording first, then every candidate at the same loudness, with the measurements folded away. To compare a
setting, add it as a factor: `--setting non_streaming_mode=false,true --requests whole,sentence`.

Send the page to the speaker, who stops as soon as they know. When nothing is close, change the reference, then a setting.

**Done when:** the speaker has chosen a candidate on the page.

## 7. Approve

The page shows the command for the choice. Run it, with the reason in the speaker's words:

```bash
uv run $EB/tools/voice_profile.py approve NAME --reference ref-long --backup ref-short --why "sounds like me on a good day"
uv run $EB/tools/voice_profile.py check NAME
```

This is the one decision made by ear. From here production runs on measured checks: words, pace, clipping, silence and
level. Re-run `config NAME --write --host ALIAS` for a voice on another machine, so its identity matches the choice.

**Done when:** `check` exits 0 and prints the approver, the date and the reason.

## 8. Hand over to voiceover

`voiceover.py script.md --out narration --voice-config NAME` narrates with it. Set disclosure per platform in the config
entry ([references/disclosure.md](references/disclosure.md)); the default is one line in the description.

**Done when:** a two-sentence script passes `voiceover_check.py` and `voice_takes.py select` in this voice.

## Checklist

- [ ] `measure` ready: 0 clipped samples, no hum, noise floor 30 dB under the speech
- [ ] Two references cut, their transcripts exact
- [ ] Profile names the speaker, the approver, the date and the projects
- [ ] The speaker chose on the audition page; `approve` recorded why
- [ ] `voice_profile.py check NAME` exits 0
- [ ] The first narration in this voice passes its checks
