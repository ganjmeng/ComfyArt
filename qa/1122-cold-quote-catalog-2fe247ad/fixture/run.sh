#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
source=$(realpath -e "${GAME_STAGE_TWO_ALPHA:?Accepted RGBA path}")
shift 2
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /tmp/ca1122pix.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir "$out" "$tmp/home"
cc -shared -fPIC -O2 "$here/loopback.c" -o "$tmp/guard.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/guard.so"   LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1   GAME_CHROMIUM="${GAME_CHROMIUM:-/usr/bin/chromium}" GAME_STAGE_TWO_ALPHA="$source" GAME_STAGE_TWO_EVIDENCE="$out"   PYTHONPATH="$repo/tests:$repo:$repo/..${GAME_TEST_PYTHONPATH:+:$GAME_TEST_PYTHONPATH}"   "${GAME_TEST_PYTHON:-python3}" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short   --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/test_native_derivative.py" "$@" 2>&1 | tee "$out/browser.log"
