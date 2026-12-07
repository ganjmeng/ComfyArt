#!/usr/bin/env bash
set -euo pipefail
umask 077

fixture=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Pinned ComfyArt checkout}")
source=$(realpath -e "${2:?Directory of unchanged corrected B and C originals}")
out=$(realpath -m "${3:?Fresh output directory}")
loopback=$(realpath -e "${YEBAI_LOOPBACK_SOURCE:?Existing loopback preload C source}")
python=${YEBAI_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
scratch=$(mktemp -d "${YEBAI_TEST_TEMP:-/tmp}/yebai-swatches.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir "$out" "$scratch/home"
cc -shared -fPIC -Wall -Wextra "$loopback" -o "$scratch/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$scratch/home" TMPDIR="$scratch" LANG=C.UTF-8 GATE=1 LD_PRELOAD="$scratch/loopback.so" \
    YEBAI_SWATCH_SOURCE="$source" YEBAI_SWATCH_OUT="$out" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    PYTHONPATH="$repo:$repo/..:$repo/tests${YEBAI_TEST_PYTHONPATH:+:$YEBAI_TEST_PYTHONPATH}" \
    "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider \
    -q --tb=short --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$fixture/test_editable_swatches.py" \
    2>&1 | tee "$out/browser.log"
