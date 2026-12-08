#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Pinned ComfyArt checkout}")
original=$(realpath -e "${2:?Archived paid Pulse PNG}")
out=$(realpath -m "${3:?Fresh evidence directory}")
[[ $# == 3 && ! -e "$out" ]]
test "$(git -C "$repo" rev-parse HEAD)" = cab4557fec223042f625e2ec28fa5f4b2fe2d815
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /tmp/ca-pulse-static.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$here/harness/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM="${PULSE_QA_CHROMIUM:-/usr/bin/chromium}" \
  PULSE_NATIVE_OUT="$out" PULSE_NATIVE_ORIGINAL="$original" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here/fixture:${PULSE_QA_PYTHONPATH:-}" \
  "${PULSE_QA_PYTHON:-python}" "$here/harness/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/fixture/test_pulse_native_type.py" \
  2>&1 | tee "$out/browser.log"
