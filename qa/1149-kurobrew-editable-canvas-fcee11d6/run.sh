#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Set the clean pinned ComfyArt checkout}")
evidence=$(realpath -e "${2:?Set the published 1149 evidence directory}")
output=$(realpath -m "${3:?Set a fresh results directory}")
python=$(command -v "${KURO_QA_PYTHON:-python3}")
extra=${KURO_QA_EXTRA_PYTHONPATH:-}
test ! -e "$output"
cd "$checkout"
test -z "$(git status --porcelain)"
mkdir -- "$output"
scratch=$(mktemp -d "${KURO_QA_TEMP:-/dev/shm}/kurobrew-editable.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home"
cc -shared -fPIC "$evidence/fixture/loopback/loopback.c" -o "$scratch/loopback.so" -ldl
env -i HOME="$scratch/home" PATH="$PATH" LANG=C.UTF-8 TMPDIR="$scratch" \
    GATE=1 LD_PRELOAD="$scratch/loopback.so" KURO_QA_ASSETS="$evidence/paid" KURO_QA_OUT="$output" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests${extra:+:$extra}" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
    COMFYART_SKIP_NODE_TESTS=1 "$python" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider \
    -q --tb=short --basetemp="$scratch/pytest" --junitxml="$output/browser.xml" "$fixture/test_editable_kurobrew.py" \
    2>&1 | tee "$output/browser.log"
