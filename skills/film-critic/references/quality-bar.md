# Default quality bar

A brief can tighten or loosen any line. Every line names how it is measured; a line with no measurement is judged and says so in the report.

| Bar | Target | Measured by |
|---|---|---|
| Frozen time | ≤ ~1 s per 30 s of regional hold, outside intended end cards and reading holds | `frame_metrics.py` `frozen_per_30s` |
| Longest hold | ≤ ~0.5 s, unless it is a deliberate reading hold on text the viewer needs | `frame_metrics.py` `longest_hold` plus a look at that frame |
| Reading time | every on-screen line is held for at least ~0.3 s per word, and no less than 1 s | contact sheet at 0.2 s around each text entrance |
| First frame | a finished composition, not a bare background or a half-entered word | `frame_metrics.py` `first_frame.edges` > 0.0005, plus a look at frame 0 |
| Contrast | text ≥ 4.5:1 (3:1 for large type) against its rendered background | `hyperframes check` or `verify_report.py --hf-project` |
| Collisions | no text overlapping text, and nothing flying through a line being read | `hyperframes check` `content_overlap`, plus dense sheets at transitions |
| Loudness | integrated -14 LUFS for music-led, -16 for narrated (±1); true peak ≤ -1 dBTP; effects under the music | `loudness.py`, `av_qa.py` pops |
| Cuts | every scene change on a beat when music-led | `verify_report.py --grid` |
| Facts | every number, name, and claim on screen appears in the facts file | critic reads every frame's text against the facts file |
| Sound off | the story reads with no audio | judged: critic watches the sheets without listening first |
| Reference parity | a stranger would put it next to the references without it looking weaker | judged; the critic names the gap in concrete terms |

A video with no bugs is not the same as a good video; the last two lines are why the critic exists.
