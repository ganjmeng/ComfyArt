#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Clean ComfyArt checkout}")
guard=$(realpath -e "${2:?Existing loopback.c}")
source=$(realpath -e "${3:?Existing Chromium output directory}")
out=$(realpath -m "${4:?New native proof directory}")
test -z "$(GIT_NO_LAZY_FETCH=1 git -C "$repo" --no-optional-locks status --porcelain 2>/dev/null)"
scratch=$(mktemp -d /dev/shm/kigu-native.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home" "$out"
cc -shared -fPIC "$guard" -o "$scratch/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$scratch/home" TMPDIR="$scratch" LANG=C.UTF-8 GATE=1 LD_PRELOAD="$scratch/loopback.so" \
    KIGU_NATIVE_EXACT="$source" KIGU_NATIVE_OUT="$out" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$repo/tests:$repo:$repo/..${KIGU_QA_PYTHONPATH:+:$KIGU_QA_PYTHONPATH}" COMFYART_SKIP_NODE_TESTS=1 \
    "${KIGU_QA_PYTHON:-python3}" -m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider -q \
    --tb=short --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_native_preview.py" 2>&1 | tee "$out/browser.log"
