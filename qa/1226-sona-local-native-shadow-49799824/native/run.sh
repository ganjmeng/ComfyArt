#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Path to the exact ComfyArt checkout}")
out=$(realpath -m "${2:?Path to a new evidence directory}")
photo=$(realpath -e "${3:?Path to the original supplier anchor PNG}")

export GIT_NO_LAZY_FETCH=1
test "$(git -C "$checkout" rev-parse HEAD 2>/dev/null)" = 4979982438716ca0af63fd257061ecaa30d119e0
test -z "$(git -C "$checkout" --no-optional-locks status --porcelain 2>/dev/null)"
test -r "$checkout/dist/index.html"
mkdir -m 700 "$out"

scratch=$(mktemp -d "${SONA_TEST_TMPDIR:-/dev/shm}/sona-tail.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir -m 700 "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$here/harness/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$checkout"
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" LANG=C.UTF-8 GATE=1 \
    LD_PRELOAD="$scratch/loopback.so" PACKAGING_QA_OUT="$out" SONA_BASELINE="$here/exact-01" SONA_PAID="$photo" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$here/harness:${SONA_TEST_PYTHONPATH:-}" \
    COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
    "${SONA_TEST_PYTHON:-python3}" -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_shadow_native.py" 2>&1 | tee "$out/browser.log"
