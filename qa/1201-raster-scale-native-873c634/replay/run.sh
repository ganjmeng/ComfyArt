#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
repo=$(pwd)
out=$(realpath -m "${1:?Fresh evidence directory}")
[[ ! -e "$out" ]]
mkdir -m 700 -p "$out/home"
guard="$out/loopback.so"
trap 'rm -f -- "$guard"' EXIT
cc -shared -fPIC -O2 -Wall -Wextra "$here/loopback.c" -o "$guard" -ldl
env -i PATH="$PATH" HOME="$out/home" TMPDIR=/tmp GATE=1 LD_PRELOAD="$guard" \
    LANG=C.UTF-8 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    RASTER_PROOF_OUT="$out" PYTHONPATH="$repo/tests:$repo:$repo/..:$here${RASTER_TEST_PYTHONPATH:+:$RASTER_TEST_PYTHONPATH}" \
    "${RASTER_PYTEST:-pytest}" -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short \
    --basetemp="$out/pytest" --junitxml="$out/browser.xml" "$here/test_1201_native_export.py" 2>&1 | tee "$out/browser.log"
