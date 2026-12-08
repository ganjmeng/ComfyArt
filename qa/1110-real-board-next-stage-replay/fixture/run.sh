#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
repo=$(pwd)
mode=${1:?base-cancel or base-compose}
out=$(realpath -m "${2:?Fresh output directory}")
source=${YTBANNER_RIGHT_RECEIPT:?Existing real right-board receipt JSON}
archive=${YTBANNER_ARCHIVE_DIR:?Frozen Lovart originals path}
[[ "$mode" == base-cancel || "$mode" == base-compose ]]
[[ ! -e "$out" && $(git rev-parse HEAD) == 1d06dd0c193e6540c267cb1253e19fcad4cd4305 ]]
mkdir -p "$out/home"
guard="$out/loopback.so"
trap 'rm -f -- "$guard"' EXIT
cc -shared -fPIC -O2 -Wall -Wextra -o "$guard" "$fixture/loopback.c" -ldl
env -i HOME="$out/home" TMPDIR=/tmp PATH="$PATH" GATE=1 LD_PRELOAD="$guard" \
    YTBANNER_MODE="$mode" YTBANNER_OUT="$out" YTBANNER_ARCHIVE_DIR="$archive" \
    YTBANNER_PINS="$fixture/child-pins.json" YTBANNER_RIGHT_RECEIPT="$source" \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$repo/tests:$repo:$repo/..:$fixture${YTBANNER_TEST_PYTHONPATH:+:$YTBANNER_TEST_PYTHONPATH}" \
    "${YTBANNER_PYTEST:-pytest}" -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short \
    "$fixture/replay.py" --basetemp "$out/pytest" --junitxml "$out/browser.xml" 2>&1 | tee "$out/browser.log"
