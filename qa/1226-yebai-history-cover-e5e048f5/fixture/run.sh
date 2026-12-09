#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
case_root=$(dirname "$here")
repo=$(realpath -e "${2:-$case_root/ComfyArt}")
out=$(realpath -m "${1:?Provide a new output directory}")
boards=$(realpath -e "${REVIEW_BOARD_DIR:-$(dirname "$case_root")/comfyart-911-frozen-evidence/qa/1100-yebai-grounded-b0d10906/live}")
pins=$(git -C "$repo" rev-parse HEAD 'HEAD^{tree}' HEAD:dist | paste -sd' ' -)
test "$pins" = 'e5e048f5a00d1706808d911a8cd6ef5919e13156 3bf6f963ab18d139c43a1a24c3002b0aa46af0f7 7351364bed6c46eb7be4e45ab30eed365c72a7c1'
test -z "$(git -C "$repo" --no-optional-locks status --porcelain)"
test ! -e "$out"
temp=$(mktemp -d /dev/shm/ybreview.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir "$out" "$temp/home"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$temp/loopback.so" -ldl

cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
  GATE=1 LD_PRELOAD="$temp/loopback.so" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM="${REVIEW_CHROMIUM:-/usr/bin/chromium}" \
  YEBAI_ARTIFACTS="$out" REVIEW_CHECKOUT_PINS="$pins" REVIEW_LOVART_B="$REVIEW_LOVART_B" REVIEW_BOARD_DIR="$boards" REVIEW_SHOT_OUT="$out" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:${REVIEW_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
  "${REVIEW_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}" "$here/playwright-replay.py" \
  -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --basetemp="$temp/pytest" \
  --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/test_imported_option_reasons.py" \
  2>&1 | tee "$out/browser.log"
