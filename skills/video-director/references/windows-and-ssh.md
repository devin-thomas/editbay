# Running the tools on Windows and over ssh

The command failures that repeat most are quoting damage in commands sent over ssh, Unix paths
handed to Windows Python, cp1252 text errors, and a Python without numpy. These habits remove all four.

## Windows

- **Tools:** `uv run $EB/tools/<tool>.py`. uv reads each tool's own dependencies.
- **Your own snippets:** `uv run --with numpy --with pillow python script.py`, so the packages are there whatever
  `python` is on PATH.
- **Text:** set `PYTHONUTF8=1` for the session (`$env:PYTHONUTF8 = "1"` in PowerShell, `export PYTHONUTF8=1` in Git Bash),
  and write `encoding="utf-8"` in every `open`, `read_text` and `subprocess.run(text=True)`.
- **Paths:** inside a script use `C:/work/clip.mp4`. `/tmp/...` and `/c/...` are Git Bash names: pass them as arguments, where
  Git Bash converts them, or use a drive path.
- **ffmpeg:** `uv run $EB/tools/ffpin.py` prints the one the tools use; `ffpin.py --dir` is the folder to put first on PATH
  for commands typed by hand.

## Over ssh

- **One short command** goes inline: `ssh render-host 'df -h ~'`.
- **Anything longer goes as a file:** write `job.sh` with LF line endings, then `ssh render-host 'bash -s' < job.sh`. Quotes,
  `$` and newlines arrive as written. From Python: `subprocess.run(["ssh", host, "bash -s"], input=script.encode())`,
  as bytes, since text mode on Windows writes CRLF.
- **ffmpeg inside a piped script** takes `-nostdin`; otherwise it reads the rest of the script as keystrokes.
- **A long render** runs detached with its log and exit code in files (`nohup sh -c 'render; echo $? > exit' > log 2>&1 &`), and
  a second command waits on the exit file.
- **PowerShell hosts** end a remote command with `; [Environment]::Exit(0)`.
- **Check the copy:** compare SHA-256 on both ends after moving a master.

Try it: `uv run --with numpy python -c "import numpy; print('caf\u00e9', numpy.__version__)"` prints café and a version.
