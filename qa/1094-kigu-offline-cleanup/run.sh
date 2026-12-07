#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Set the clean pinned ComfyArt checkout}")
archives=$(realpath -e "${2:?Set the published evidence checkout}")
output=$(realpath -m "${3:?Set a fresh results directory}")
python=$(command -v "${KIGU_QA_PYTHON:-python3}")
extra=${KIGU_QA_EXTRA_PYTHONPATH:-}
original=$(realpath -e "$archives/qa/1094-kigu-exact-qwen-29950838/paid/supplier-original.png")
guard=$(realpath -e "$archives/qa/product-packaging-native-befc01b/fixture/loopback.c")
test ! -e "$output"
cd "$checkout"
test -z "$(git status --porcelain)"
mkdir -- "$output"
scratch=$(mktemp -d "${KIGU_QA_TEMP:-/dev/shm}/kigu-local-edit.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home"
cc -shared -fPIC "$guard" -o "$scratch/loopback.so" -ldl
env -i HOME="$scratch/home" PATH="$PATH" LANG=C.UTF-8 TMPDIR="$scratch" \
    GATE=1 LD_PRELOAD="$scratch/loopback.so" KIGU_ORIGINAL="$original" KIGU_OUT="$output" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests${extra:+:$extra}" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
    COMFYART_SKIP_NODE_TESTS=1 "$python" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider \
    -q --tb=short --basetemp="$scratch/pytest" --junitxml="$output/browser.xml" "$fixture/test_kigu_cleanup.py" \
    2>&1 | tee "$output/browser.log"
