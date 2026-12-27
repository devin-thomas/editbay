# Handing a run to another agent or machine

The other side starts with only what you pin. Before dispatch:

1. Commit the skills, scripts, brief and transcript the run reads, and list them under `Sources` in `EDIT.md`.
2. Put the media where the other machine can fetch it.
3. `uv run $EB/tools/edit_brief.py handoff EDIT.md` writes `handoff.json`: the commit, and a SHA-256 and size for every file.
   It prints the command for anything still uncommitted or absent.
4. Give public URLs or files. A page behind a sign-in is captured first and handed over as a file.
5. Write the proof as numbers: duration, frame size, fps, loudness, the gates that must pass, where results are copied.
6. The other side checks the hashes before it starts, and returns its output with a hash and the gate lines it printed.
