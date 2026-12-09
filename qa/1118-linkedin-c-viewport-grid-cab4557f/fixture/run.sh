#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$here")
repo=$(realpath -e "${2:-$scratch/comfyart-1092-gate-browser-compat/exact/ComfyArt}")
out=$(realpath -m "${1:?Specify a new output folder}")
harness="$here/harness"
source=$(realpath -e "${ALEX_PAID_ORIGINAL:-$scratch/comfyart-911-frozen-evidence/qa/1118-alex-chen-native-eaab099c/paid/supplier-original.png}")
lovart=$(realpath -e "${ALEX_LOVART_ARCHIVE:-$scratch/comfyart-911-frozen-evidence/911/lovart-ai/linkedin-banner}")
[[ ! -e "$out" && "$out" != "$repo" && "$out" != "$repo/"* ]]
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = cab4557fec223042f625e2ec28fa5f4b2fe2d815

tmp=$(mktemp -d /tmp/ca-alex-final-preview.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$harness/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM="${ALEX_CHROMIUM:-/usr/bin/chromium}" \
  ALEX_PREVIEW_OUT="$out" ALEX_PAID_ORIGINAL="$source" ALEX_LOVART_ARCHIVE="$lovart" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$harness:${ALEX_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
  "${ALEX_PYTHON:-/workspace/.comfyart-test/bin/python}" "$harness/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/test_direction_c_preview.py" \
  2>&1 | tee "$out/browser.log"
