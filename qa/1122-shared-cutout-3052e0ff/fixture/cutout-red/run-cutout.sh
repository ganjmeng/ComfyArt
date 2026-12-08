#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact ComfyArt checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
loopback=$(realpath -e "${GAME_LOOPBACK_SOURCE:-$here/../loopback.c}")
python=${GAME_TEST_PYTHON:-python3}
shift 2
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d "${GAME_TEST_TEMP:-/tmp}/comfyart-xingqiong.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir "$out" "$tmp/home"
cc -shared -fPIC -O2 "$loopback" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
    LANG=C.UTF-8 GAME_CHROMIUM="${GAME_CHROMIUM:-/usr/bin/chromium}" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    GAME_ANCHOR_EVIDENCE="$out" PYTHONPATH="$here:$repo:$repo/..:$repo/tests${GAME_TEST_PYTHONPATH:+:$GAME_TEST_PYTHONPATH}" \
    "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_native_cutout.py" "$@" \
    2>&1 | tee "$out/browser.log"
