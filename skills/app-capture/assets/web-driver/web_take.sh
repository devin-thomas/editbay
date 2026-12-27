#!/bin/bash
# Record a public web page in Mobile Safari on the iOS Simulator, as a constant-rate mp4.
#
#   ACTIONS="wait:1;drag:up:900:4;wait:1;tap:Get started" ./web_take.sh takes/w1.mp4 12 https://example.com
#
# Writes <out>.mp4, .raw.mov (as recorded), .clock and .events (for sim_take.py events), .take.json (what was
# recorded, for the asset ledger) and .driver.log.
# Env: SIM_NAME (default "editbay web capture", created if missing), SIM_TYPE (iPhone-17-Pro), FPS (60, or 24 for a
# cinematic piece), APPEARANCE (dark), SETTLE (8 s for the page to load), WARMUP (15 s for the first page after a
# cold boot), BUILD (the commit or release of the site), KEEP_BOOTED=1, EB (the editbay root when this folder is
# copied into a project).
set -euo pipefail
OUT=$1; SECS=$2; URL=$3
HERE=$(cd "$(dirname "$0")" && pwd); EB=${EB:-$(cd "$HERE/../../../.." && pwd)}
uv run "$EB/tools/sim_take.py" public-url "$URL"
NAME=${SIM_NAME:-"editbay web capture"}
TYPE=com.apple.CoreSimulator.SimDeviceType.${SIM_TYPE:-iPhone-17-Pro}
FPS=${FPS:-60}; APPEARANCE=${APPEARANCE:-dark}; ACTIONS=${ACTIONS:-wait:1}
BASE="${OUT%.*}"; RAW="$BASE.raw.mov"; CLOCK="$BASE.clock"; DLOG="$BASE.driver.log"
mkdir -p "$(dirname "$OUT")"

UDID=$(xcrun simctl list devices | grep -F "$NAME (" | grep -oE '[0-9A-F-]{36}' | head -1 || true)
if [ -z "$UDID" ]; then
  RT=$(xcrun simctl list runtimes | grep -oE 'com\.apple\.CoreSimulator\.SimRuntime\.iOS-[0-9-]+$' | tail -1)
  [ -z "$RT" ] && { echo "no iOS simulator runtime: xcodebuild -downloadPlatform iOS" >&2; exit 2; }
  UDID=$(xcrun simctl create "$NAME" "$TYPE" "$RT")
fi
cleanup() { xcrun simctl status_bar "$UDID" clear 2>/dev/null || true
            [ "${KEEP_BOOTED:-0}" = 1 ] || xcrun simctl shutdown "$UDID" 2>/dev/null || true; }
trap cleanup EXIT
open_url() { xcrun simctl openurl "$UDID" "$1" || { sleep 5; xcrun simctl openurl "$UDID" "$1"; }; }
COLD=0; xcrun simctl list devices booted | grep -qF "$UDID" || COLD=1
xcrun simctl boot "$UDID" 2>/dev/null || true
xcrun simctl bootstatus "$UDID" -b >/dev/null
xcrun simctl ui "$UDID" appearance "$APPEARANCE"
xcrun simctl status_bar "$UDID" override --time 9:41 --dataNetwork wifi --wifiMode active --wifiBars 3 \
  --cellularMode active --cellularBars 4 --batteryState charged --batteryLevel 100
if [ "$COLD" = 1 ]; then open_url "$URL"; sleep "${WARMUP:-15}"; fi
open_url "$URL"
sleep "${SETTLE:-8}"

DD=${DRIVER_BUILD:-$HOME/.cache/editbay/web-driver}
XCTR=$(ls "$DD"/Build/Products/*.xctestrun 2>/dev/null | head -1 || true)
if [ -z "$XCTR" ]; then
  command -v xcodegen >/dev/null || { echo "xcodegen is missing: brew install xcodegen" >&2; exit 2; }
  mkdir -p "$DD/src"
  cp -R "$HERE/Host" "$HERE/UITests" "$HERE/project.yml" "$DD/src/"  # the generated project stays out of the plugin
  (cd "$DD/src" && xcodegen generate -q && nice -n 10 xcodebuild build-for-testing -project WebDriver.xcodeproj \
    -scheme WebDriver -destination "id=$UDID" -derivedDataPath "$DD" > "$DD.build.log" 2>&1) \
    || { echo "driver build failed, see $DD.build.log" >&2; exit 3; }
  XCTR=$(ls "$DD"/Build/Products/*.xctestrun | head -1)
fi
GO=$(mktemp -u /tmp/webdriver-go.XXXXXX)
TEST_RUNNER_SIM_ACTIONS="$ACTIONS" TEST_RUNNER_SIM_GO_FILE="$GO" xcodebuild test-without-building \
  -xctestrun "$XCTR" -destination "id=$UDID" > "$DLOG" 2>&1 &
DRV=$!
for _ in $(seq 1 600); do grep -q "SIMDRIVER ready" "$DLOG" && break; sleep 0.1; done
grep -q "SIMDRIVER ready" "$DLOG" || { echo "the driver never got ready, see $DLOG" >&2; exit 3; }

rm -f "$RAW"; : > "$CLOCK"
xcrun simctl io "$UDID" recordVideo --codec=h264 --force "$RAW" 2> >(while IFS= read -r line; do
  python3 -c "import sys,time; print('rec', repr(time.time()), sys.argv[1])" "$line"; done >> "$CLOCK") &
REC=$!
for _ in $(seq 1 100); do grep -q "Recording started" "$CLOCK" && break; sleep 0.2; done
T0=$(date +%s)
touch "$GO"
STATUS=0; wait $DRV || STATUS=$?
rm -f "$GO"
T=$(( $(date +%s) - T0 ))
sleep "$(python3 -c "print(max(0, $SECS - $T + 0.5))")"
kill -INT $REC; wait $REC || true
grep -h "EVT " "$DLOG" | sed 's/^.*EVT /EVT /' > "$BASE.events" || true

uv run "$EB/tools/sim_take.py" cfr "$RAW" --seconds "$SECS" --fps "$FPS" --out "$OUT"
python3 - "$BASE.take.json" "$URL" "$FPS" "$SECS" "$NAME" "${SIM_TYPE:-iPhone-17-Pro}" "${BUILD:-}" "$ACTIONS" <<'PY'
import datetime, json, sys
path, url, fps, seconds, name, device, build, actions = sys.argv[1:]
json.dump({"url": url, "fps": float(fps), "seconds": float(seconds), "simulator": name, "device": device,
           "build": build, "actions": actions, "recorded": datetime.datetime.now().isoformat(timespec="seconds")},
          open(path, "w", encoding="utf-8"), indent=1)
PY
[ "$STATUS" = 0 ] || { echo "an action failed, see $DLOG (it prints the page's elements): fix ACTIONS and record again" >&2; exit 1; }
uv run "$EB/tools/sim_take.py" check "$OUT" --seconds "$SECS" --fps "$FPS"
