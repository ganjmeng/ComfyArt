#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Provide exact clean product checkout}")
shared=$(realpath -e "${2:?Provide existing loopback fixture directory}")
out=$(realpath -m "${3:?Provide fresh output directory}")
python_bin=$(command -v "${STOP_REPLAY_PYTHON:-python3}")
extra=${STOP_REPLAY_PYTHONPATH:-}
cd "$checkout"
[[ ! -e "$out" && -z $(git status --porcelain) ]]
case "$out/" in "$checkout/"*) exit 2;; esac
mkdir -m 700 "$out"
tmp=$(mktemp -d "${STOP_REPLAY_TMP_ROOT:-/tmp}/comfyart-stop-replay.XXXXXX")
trap 'rm -r -- "$tmp"; rm -f -- "$out/loopback.so"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$out/loopback.so" \
    PACKAGING_QA_OUT="$out" PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$shared${extra:+:$extra}" \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/native_stop.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
