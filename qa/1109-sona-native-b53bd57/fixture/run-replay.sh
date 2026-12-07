#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Pinned clean ComfyArt checkout}")
output=$(realpath -m "${2:?Fresh results directory}")
pins=$(realpath -e "${3:?Source tree + dist pins JSON}")
manifest=$(realpath -e "${4:?Paid asset manifest JSON}")
test -z "$(git -C "$checkout" status --porcelain)"
test ! -e "$output"
scratch=$(mktemp -d "${SONA_REPLAY_TEMP:-/tmp}/comfyart-sona-replay.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home" "$output"
cc -Wall -Wextra -shared -fPIC "$fixture/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$checkout"
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" GATE=1 LD_PRELOAD="$scratch/loopback.so" \
 SONA_MODE=anchored SONA_OUT="$output" SONA_PINS="$pins" SONA_ORIGINALS_MANIFEST="$manifest" \
 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 GIT_NO_LAZY_FETCH=1 \
 PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$fixture${SONA_TEST_PYTHONPATH:+:$SONA_TEST_PYTHONPATH}" \
 "${SONA_TEST_PYTHON:-python3}" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider \
 -q --tb=short --basetemp="$scratch/pytest" --junitxml="$output/browser.xml" "$fixture/replay.py" \
 2>&1 | tee "$output/browser.log"
