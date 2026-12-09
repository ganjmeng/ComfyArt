#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
case_root=$(dirname "$here")
repo=$(realpath -e "${2:-$case_root/ComfyArt}")
out=$(realpath -m "${1:?Provide a new output directory}")
boards=$(realpath -e "${REVIEW_BOARD_DIR:-$(dirname "$case_root")/comfyart-911-frozen-evidence/qa/1100-yebai-grounded-b0d10906/live}")
pins=$(git -C "$repo" rev-parse HEAD 'HEAD^{tree}' HEAD:dist | paste -sd' ' -)
test "$pins" = '0558963430f43eadc8bac13fcac990f26a4c2257 c289cd4f17c51a9c5180e9adb242b5d8c82774fa 5a9c87a99c6076abf30d4f0e87a4efc14171216a'
test -z "$(git -C "$repo" status --porcelain)"
test ! -e "$out"
temp=$(mktemp -d /tmp/comfyart-zip-review.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir "$out" "$temp/home"
test "$(stat -c %d "$boards")" = "$(stat -c %d "$temp")"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$temp/loopback.so" -ldl

cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
  GATE=1 LD_PRELOAD="$temp/loopback.so" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM="${REVIEW_CHROMIUM:-/usr/bin/chromium}" \
  REVIEW_CHECKOUT_PINS="$pins" REVIEW_BOARD_DIR="$boards" REVIEW_SHOT_OUT="$out" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:${REVIEW_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
  "${REVIEW_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}" "$here/playwright-replay.py" \
  -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --basetemp="$temp/pytest" \
  --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/test_imported_option_reasons.py" \
  2>&1 | tee "$out/browser.log"
