#!/usr/bin/env bash
set -euo pipefail
umask 077

fixture=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${1:?exact heartbeat candidate checkout}")
native=$(realpath -e "${2:?directory of the existing frozen native replay}")
out=$(realpath -m "${3:?new persistent evidence and release directory}")
scenario=$(realpath -e "${4:?head-bound scenario JSON}")
official=$(realpath -e "${5:?head-bound official canceled quote receipt}")
proof=$(realpath -e "${6:?head-bound delayed dry proof directory}")
attempt=$(realpath -m "${7:?stable per-case attempt path}")
plan=
if test -n "${8:-}"; then
  plan=$(realpath -e "$8")
  test "$(dirname "$plan")" = "$(dirname "$scenario")"
fi
auth=$(realpath -e "${BOARD_AUTH_FILE:?protected supplier credential file}")

test "${BOARD_LIVE_APPROVED:-no}" = yes
test -n "${BOARD_LIVE_MAX_USD:?explicit maximum amount}"
test ! -e "$out"
test -d "$(dirname "$attempt")" && test ! -e "$attempt"
case "$out:$attempt" in /dev/shm/*|*:/dev/shm/*) exit 2 ;; esac
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /dev/shm/comfyart-board-live.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$out" "$tmp/home" "$tmp/browser"

cd "$repo"
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" \
  HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  BANNER_MODE=frozen BANNER_ARTIFACTS="$tmp/browser" POSTER_CHROMIUM="${BOARD_CHROMIUM:-/usr/bin/chromium}" \
  BOARD_LIVE_APPROVED=yes BOARD_LIVE_MAX_USD="$BOARD_LIVE_MAX_USD" BOARD_LIVE_OUT="$out" \
  BOARD_AUTH_FILE="$auth" BOARD_LIVE_ATTEMPT="$attempt" BOARD_LIVE_DELAYED_PROOF="$proof" \
  BOARD_OFFICIAL_QUOTE_RECEIPT="$official" IMAGE_DRY_SCENARIO="$scenario" BOARD_PROMPT_PLAN="$plan" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$native:$fixture${BOARD_TEST_PYTHONPATH:+:$BOARD_TEST_PYTHONPATH}" \
  "${BOARD_QA_PYTHON:-python}" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest \
  -p no:cacheprovider --basetemp="$tmp/pytest" -q --tb=short --show-capture=no "$fixture/test_one_job_live.py" \
  --junitxml="$out/browser.xml" 2>&1 | tee "$out/browser.log"
