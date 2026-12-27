# Reference length and pace

Measured on one voice: 7 references, 6 lines, 2 seeds each, one request per line, transcript mode (icl), model defaults.

| Reference | Mean pace of what it generates |
| --- | --- |
| 5.1 s, neutral | 179 words a minute |
| 11.2 s, neutral | 195 |
| 14.5 s, neutral | 199 |
| 17.4 s, expressive | 201 |
| 20.4 s, neutral | 196 |
| 21.5 s, technical | 204 |
| speaker embedding only (xvector), any length | 164 to 174 |

Every length was accurate, so words do not separate them; pace and likeness do. The speaker chose the 11 s one by ear.
Audition a 5 s and an 11 s reference first.

A second voice, a public-domain reader with an 8.4 s reference, tested the two settings that could change the pace (six
lines, two seeds, 48 takes on an NVIDIA GPU):

| Setting | One request a sentence | The whole line in one request | Wrong words, of 24 takes |
| --- | --- | --- | --- |
| `non_streaming_mode=False` (the package's default for clones) | 146 words a minute | 154 | 8 |
| `non_streaming_mode=True` | 142 | 154 | 4 |

So the setting does not change the pace, it stays at its default, and sentence requests are what slow a voice down: 5 to 8% here, and from 201 and 171
to 144 on the first voice, joined with 0.4 s. A wrong word then costs one sentence to repair. Upstream did measure drift
inside one long generation from a 12.9 s reference and none with `True`
([QwenLM/Qwen3-TTS#362](https://github.com/QwenLM/Qwen3-TTS/pull/362)), so compare it when a voice speeds up within a line:

```bash
uv run $EB/tools/voice_audition.py run --voice NAME --references ref-long --setting non_streaming_mode=false,true --requests whole,sentence
```

`approve ... --set non_streaming_mode=true` makes the other one the voice's setting.

`voice_audition.py likeness` catches a wrong voice: in that audition every clone scored nearer the speaker's recordings
than another voice did. It cannot rank references, because the speaker's favourite was not the top score.
