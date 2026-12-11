#!/usr/bin/env bash
set -euo pipefail
umask 077
here=/workspace/qa-1251/run
checkout=/workspace/qa-1251/stage/ComfyArt
pin=e5e048f5a00d1706808d911a8cd6ef5919e13156
out=$(realpath -m "${1:?out}")
test "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" rev-parse HEAD)" = "$pin"
test -z "$(git -C "$checkout" status --porcelain)"
mkdir -m 700 "$out"
scratch=$(mktemp -d /tmp/nw.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir -m 700 "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$checkout"
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" LANG=C.UTF-8 LD_PRELOAD="$scratch/loopback.so" FONTCONFIG_FILE=/workspace/qa-1251/fonts/fonts.conf \
    PACKAGING_QA_OUT="$out" \
    SONA_ARCHIVED_PNG=/workspace/qa-1263/inputs/after-1x.png \
    SONA_SOURCE_PHOTO=/workspace/qa-1263/inputs/supplier-anchor.png \
    SONA_SCENE_PROOF=/workspace/qa-1263/inputs/delivery-proof.json \
    SONA_RECORDED=/workspace/qa-1251/archive/recorded-native-export.json \
    SONA_SKILL_ZIP=/workspace/qa-1251/fixture/editable-photo-shadow-finishing.zip \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$here:/workspace/.venv-review/lib/python3.13/site-packages" \
    COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_LLM_MAX_ATTEMPTS=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
    /workspace/.venv-review/bin/python -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_wording.py" 2>&1 | tee "$out/browser.log"
