#!/usr/bin/env bash
set -euo pipefail
umask 077

fixture=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${1:?exact checkout with tracked dist}")
reference=$(realpath -e "${2:?archived input/garment-input.png}")
output=$(realpath -m "${3:?fresh output directory}")
mode=with-garment
pins=$(realpath -e "${STUDIO_CANDIDATE_PINS:-$fixture/pins-authenticated-source-dac5b42e.json}")
case "$mode" in
  with-garment|cancel|missing-garment|omitted-reference|different-reference) ;;
  *) printf 'Unsupported offline mode %s\n' "$mode" >&2; exit 2 ;;
esac

test ! -e "$output"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /dev/shm/comfyart-studio-a.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$output" "$tmp/home"
ln -s "$repo" "$tmp/ComfyArt"
cc -Wall -Wextra -shared -fPIC "$fixture/loopback.c" -o "$tmp/loopback.so" -ldl

cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LD_PRELOAD="$tmp/loopback.so" GATE=1 \
  STUDIO_LOOPBACK_RESULT_DELAY="${STUDIO_LOOPBACK_RESULT_DELAY:-0}" STUDIO_REAL_ORIGINAL="$fixture/../live/supplier-original.png" STUDIO_MODE="$mode" STUDIO_OUT="$output" STUDIO_REFERENCE_PNG="$reference" STUDIO_PINS="$pins" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  PYTHONPATH="$tmp:$repo:$repo/..:$repo/tests:$fixture${STUDIO_TEST_PYTHONPATH:+:$STUDIO_TEST_PYTHONPATH}" \
  "${STUDIO_QA_PYTHON:-python}" -m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider \
  -q --tb=short --basetemp="$tmp/pytest" --junitxml="$output/browser.xml" "$fixture/replay_raw.py" \
  2>&1 | tee "$output/browser.log"
