#!/usr/bin/env bash
# Validate the plugin, then run every test file, several at once. One line per file; a failing file prints its end.
# Usage: scripts/run-tests.sh [how many at once, default 4] [name filter]
cd "$(dirname "$0")/.." || exit 2
run() {
  file=$1 started=$SECONDS log=$(mktemp)
  if (cd "$(dirname "$file")" && PYTHONPATH="$PWD:$ROOT/tests" timeout 420 python -m unittest -q "$(basename "$file" .py)") > "$log" 2>&1; then
    echo "ok   $file $((SECONDS - started))s, $(grep -o 'Ran [0-9]* tests\?' "$log") $(grep -o 'skipped=[0-9]*' "$log")"
  else
    echo "FAIL $file $((SECONDS - started))s"; tail -30 "$log"
  fi
  rm -f "$log"
}
export -f run; export ROOT=$PWD
python3 scripts/validate.py || exit 1
# Every package a test imports itself. The tools bring their own through uv.
PACKAGES=av,numpy,pillow,soundfile,soxr,playwright,'opencv-python-headless<5','uppercut-beat-grid[librosa]>=1.3.1','uppercut-caption-groups[fonts]>=1.1.0','uppercut-av-align>=1.1.0',uppercut-contact-sheet,uppercut-ffmpeg-loudness,uppercut-rawvideo-encoder,uppercut-revisioned-file,'uppercut-screen-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-screen-text%401.0.1/uppercut_screen_text-1.0.1-py3-none-any.whl','uppercut-speech-text @ https://github.com/uppercut-labs/py-kit/releases/download/uppercut-speech-text%401.0.0/uppercut_speech_text-1.0.0-py3-none-any.whl',uppercut-subprocess-runner,uppercut-tts-worker,"uppercut-video-checks>=1.1.2"
ENVIRONMENT=$(mktemp -d) && trap 'rm -rf "$ENVIRONMENT"' EXIT
uv venv -q --python 3.12 "$ENVIRONMENT/venv" && export VIRTUAL_ENV="$ENVIRONMENT/venv" || exit 1
IFS=, read -r -a LIST <<< "$PACKAGES"; uv pip install -q "${LIST[@]}" || exit 1
export EDITBAY_RECORDS="$ENVIRONMENT/records.jsonl"   # the tests' own, not the user's
export PATH="$VIRTUAL_ENV/bin:$VIRTUAL_ENV/Scripts:$PATH"
FILES=$(find tests -name 'test_*.py' | grep -e "${2:-.}" | sort)
# The run from a raw take to a delivery renders and checks a whole video: it gets every core, after the others.
{ grep -v test_end_to_end <<< "$FILES" | xargs -r -P "${1:-4}" -I{} bash -c 'run {}'
  grep test_end_to_end <<< "$FILES" | xargs -r -I{} bash -c 'run {}'; } > "${TMPDIR:-/tmp}/editbay-tests.log"
cat "${TMPDIR:-/tmp}/editbay-tests.log"
! grep -q '^FAIL' "${TMPDIR:-/tmp}/editbay-tests.log"
