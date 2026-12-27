# Pacing a rough cut

- `--keep-gap` is the breath left where dead air was removed. The default 0.24 s suits explainers; 0.16-0.2 s fast
  shorts; 0.4-0.5 s reflective or emotional delivery (over 0.5 s a join reads as dead air and the render fails it).
  A cut with no air sounds robotic.
- `--max-gap` decides what counts as dead air. Below 0.5 s you start cutting phrasing, not silence.
- Fillers: "um/uh/erm" with a pause on both sides come out. One spoken straight into its neighbours stays: cutting it
  clips the word beside it, which is heard more than the um. Leave "like" and "you know" unless the speaker asks: they carry rhythm
  and meaning, and removing them mid-phrase leaves jumps you can hear.
- Retakes: when a speaker restarts, the second take is the keeper almost always. When the first take has the better
  energy, `--use-take t1:1` swaps it in; the page from cut_review.py plays the takes side by side.
- Every removal on camera is a potential jump cut. `cut/JUMPS.json` holds a punch-in for each. Two jumps
  within 3 s read as a glitch: `cut_render.py` names them, and one `cover` cue over both is calmer than two punch-ins.
- A pause with a laugh, a clap or a moving screen in it is left for a decision. `--protect` the pause before a punchline:
  nothing in the sound or the picture marks it.
- Camera footage always moves, so its silences are cut by sound alone. When a screen recording carries a webcam bubble,
  say `--picture screen`.
