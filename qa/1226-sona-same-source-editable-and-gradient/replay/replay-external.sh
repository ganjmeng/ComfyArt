#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "$1"); output=$(realpath -m "$2"); source=$(realpath -e "$3")
shared="${SONA_SHARED_FIXTURE:-$here}"
python="${SONA_PYTHON:-python3}"
pythonpath="${SONA_EXTRA_PYTHONPATH:-}"
cd "$checkout"
export GIT_NO_LAZY_FETCH=1
expected=${SONA_EXPECTED_HEAD:?Set the reviewed export candidate commit}
dist=${SONA_EXPECTED_DIST:?Set the reviewed export candidate dist tree}
[[ "$expected" =~ ^[0-9a-f]{40}$ && "$dist" =~ ^[0-9a-f]{40}$ ]]
test "$(git rev-parse HEAD)" = "$expected"
test "$(git rev-parse HEAD:dist)" = "$dist"
test -z "$(git --no-optional-locks status --porcelain)"
mkdir -m 700 "$output"
git rev-parse HEAD HEAD^{tree} HEAD:dist | jq -Rs 'split("\n")|{head:.[0],tree:.[1],dist:.[2]}' > "$output/pins.json"
temp=$(mktemp -d /dev/shm/sona-artboard-export.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir -m 700 "$temp/home"
cc -shared -fPIC -O2 "$shared/loopback.c" -o "$temp/loopback.so" -ldl
env -i HOME="$temp/home" PATH="$PATH" TMPDIR="$temp" LANG=C.UTF-8 GATE=1 LD_PRELOAD="$temp/loopback.so" \
  PACKAGING_QA_OUT="$output" SONA_PAID="$source" PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$shared:$pythonpath" \
  COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  SONA_EXPECTED_HERO_SHA="${SONA_EXPECTED_HERO_SHA:-}" SONA_WEIGHT_PLAN="${SONA_WEIGHT_PLAN:-}" \
  SONA_LAYOUT_DATA="${SONA_LAYOUT_DATA:-}" \
  "$python" -B -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$temp/pytest" --junitxml="$output/browser.xml" "$here/test_external_editable.py" 2>&1 | tee "$output/browser.log"
