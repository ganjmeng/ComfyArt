#!/usr/bin/env bash
set -euo pipefail
umask 077

fixture=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${1:?exact candidate checkout}")
native=$(realpath -e "${2:?directory of the existing frozen native replay}")
out=$(realpath -m "${3:?fresh evidence directory}")
scenario=$(realpath -e "${4:-$fixture/scenario.json}")
mode=${5:-dry}
case "$mode" in
  dry) test_file=test_one_job.py ;;
  simulate-live) test_file=test_live_browser_simulation.py ;;
  *) exit 2 ;;
esac
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /dev/shm/comfyart-board-one-image.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$tmp/loopback.so" -ldl

cd "$repo"
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 BANNER_MODE=frozen BANNER_ARTIFACTS="$out" \
  POSTER_CHROMIUM="${BOARD_CHROMIUM:-/usr/bin/chromium}" IMAGE_DRY_SCENARIO="$scenario" \
  BOARD_OFFICIAL_QUOTE_RECEIPT="${BOARD_OFFICIAL_QUOTE_RECEIPT:-}" \
  BOARD_RESULT_DELAY_SECONDS="${BOARD_RESULT_DELAY_SECONDS:-0}" \
  BOARD_ORIGINAL_FILE="${BOARD_ORIGINAL_FILE:-}" \
  BOARD_PROMPT_PLAN="${BOARD_PROMPT_PLAN:-}" \
  BOARD_LIVE_DELAYED_PROOF="${BOARD_LIVE_DELAYED_PROOF:-}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$native:$fixture${BOARD_TEST_PYTHONPATH:+:$BOARD_TEST_PYTHONPATH}" \
  "${BOARD_QA_PYTHON:-python}" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest \
  -p no:cacheprovider --basetemp="$tmp/pytest" -q --tb=short "$fixture/$test_file" \
  --junitxml="$out/browser.xml" 2>&1 | tee "$out/browser.log"
