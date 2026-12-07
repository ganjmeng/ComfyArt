#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${1:?Provide exact candidate checkout}")
shared=$(realpath -e "${2:?Provide shared browser fixture}")
source=$(realpath -e "${3:?Provide frozen input}")
original=$(realpath -e "${4:?Provide archived real paid result}")
out=$(realpath -m "${5:?Provide fresh evidence directory}")
qa=$(command -v "${PORTRAIT_PROBE_QA_PYTHON:-python3}")
extra=${PORTRAIT_PROBE_TEST_PYTHONPATH:-}
[[ ! -e "$out" && -z $(git -C "$repo" status --porcelain) ]]
tmp=$(mktemp -d /tmp/comfyart-31-closeout.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$shared/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i HOME="$tmp/home" TMPDIR="$tmp" PATH="$PATH" LD_PRELOAD="$tmp/loopback.so" GATE=1 \
  PACKAGING_QA_OUT="$out" PORTRAIT_PROBE_CASE="$here/CASE-CROP.json" PORTRAIT_PROBE_PIN="$(cat "$here/PIN-FIXED.json")" \
  PORTRAIT_PROBE_SOURCE="$source" PORTRAIT_REPLAY_ARCHIVED_ORIGINAL="$original" \
  PORTRAIT_PROBE_BROKER=unused PORTRAIT_PROBE_GRANT=unused \
  PYTHONPATH="$repo:$repo/..:$repo/tests:$here:$shared${extra:+:$extra}" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  "$qa" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/replay.py" 2>&1 | tee "$out/browser.log"
