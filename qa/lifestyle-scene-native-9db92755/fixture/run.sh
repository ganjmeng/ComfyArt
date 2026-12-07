#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
qa_root=$(dirname "$(dirname "$here")")
archives=$(dirname "$qa_root")
checkout=$(realpath -e "${KAIRO_CHECKOUT:-$PWD}")
out=$(realpath -m "${1:?Provide a fresh output directory outside the product checkout}")
shared=$(realpath -e "${KAIRO_LOOPBACK_FIXTURE_DIR:-$qa_root/product-packaging-native-befc01b/fixture}")
ref=$(realpath -e "${KAIRO_REFERENCE:-$archives/911/lifestyle-scene/product-original.png}")
original=$(realpath -e "${KAIRO_ORIGINAL:-$qa_root/pr1085-66ab777e/originals/ws_969f5eedeb30_0.png}")
python_bin=$(command -v "${KAIRO_QA_PYTHON:-python3}")
extra=${KAIRO_TEST_PYTHONPATH:-}
cd "$checkout"
case "$out/" in "$checkout/"*) echo 'Output directory must be outside the checkout' >&2; exit 2;; esac
[[ ! -e "$out" && -z $(git status --porcelain) ]]
mkdir -m 700 "$out"
tmp=$(mktemp -d /tmp/comfyart-kairo.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
    PACKAGING_QA_OUT="$out" KAIRO_REFERENCE="$ref" KAIRO_ORIGINAL="$original" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$here:$shared${extra:+:$extra}" \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/replay.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
