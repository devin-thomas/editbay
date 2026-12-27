# Revision round

For notes on a version the creator has watched. The aim is one round per set of notes.

1. **Write the notes down.** One row per note in `review/notes.json` (the review page writes the same file): `id`,
   `round`, `target` (file), `time`, `words` (theirs, copied), `state: open`, `evidence`.
2. **List what stays.** Everything the creator praised or left alone, with its time range. This is the part of the
   picture and sound that must come out identical.
3. **Find every instance.** A named fault at 0:14 is a class. Search the whole piece for it: the same component in
   other scenes, the same font size, the same transition, the same word in captions. Give each instance its own time in the
   note's row, and fix the shared cause.
4. **Move timing by numbers.** Each overlay's time is a number in `beats/beats.json`: `offset` (seconds from the spoken word)
   and `hold`. The creator can nudge a card there, or drag it in Studio (`uv run $EB/tools/hf.py preview --background`).
   For an editor working in their own timeline, export the cut as FCPXML and the overlays as ProRes 4444
   (`--format mov`).
5. **Send excerpts.** Render just the changed moments, 3 to 8 seconds each with a second either side, and send them
   together, labelled with the note they answer. Fix from the replies while a change still costs seconds.
6. **One full render**, at the settings the master will use.
7. **Compare.** `render_diff.py OLD NEW --changed A:B,C:D` passes when the picture and sound outside the listed ranges
   match the version they approved. When something else moved, restore it and render again.
8. **Close each note** with its evidence: the time and the frame, strip or measurement that shows the fix. Then write
   the round's entry in `EDIT.md`.

When a note is about the words or their order, change the cut first, lock it again, and re-anchor the beats: every cue
follows its word.
