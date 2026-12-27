# RETRO.md

```markdown
# Retro: <project> (<date>)

| # | kind | evidence | lesson | owner | change | applied |
|---|---|---|---|---|---|---|
| 1 | creator note | 0:16 "gap between steps feels dead" | hold scenes until the next step's first word | beat-sheet references | until_start field; rule added | 1a2b3c4 |
| 2 | QA repair (pass 1) | qa/REPORT.md #3 | checklist lines must be proved by this video's gates | render-verify | rule added to gates.md | 1a2b3c4 |
| 3 | repeat | said in two briefs: "no orange" | brand rule, not a prompt | the artist brand profile | forbidden devices | brands/example.json |
| 4 | tool surprise | render measured -16.1 LUFS from a -14.3 mix | HyperFrames changes the render level | sound-bed + remux_audio.py | new step and tool | |
```

Kinds: creator note, QA repair, repeat, tool surprise, cost. Evidence is a timestamp, a file, or a measurement.
`applied` is the file or commit that holds the change; `retro_scan.py` lists the rows where it is empty, and `--save` fills
them. A row with
owner `project only` stays in the project, and so does a script it names.
