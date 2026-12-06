#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd)
qa_root=$(dirname "$(dirname "$here")")
checkout=$(realpath -e "${CLOTHING_CHECKOUT:-$PWD}")
out=$(realpath -m "${1:?Pass a fresh output directory outside the checkout}")
shared=$(realpath -e "${CLOTHING_LOOPBACK_FIXTURE_DIR:-$qa_root/product-packaging-native-befc01b/fixture}")
archives_root=$(dirname "$qa_root")
references=$(realpath -e "${CLOTHING_REFERENCES:-$archives_root/911/lovart-ai/clothing-swap}")
historical=$(realpath -e "${CLOTHING_HISTORICAL:-$archives_root/911/ours/clothing-swap/main-88cbd358}")
python_bin=$(command -v "${CLOTHING_QA_PYTHON:-python3}")
python_path="$checkout:$(dirname "$checkout"):$shared"
if [[ -n ${CLOTHING_TEST_PYTHONPATH:-} ]]; then
    python_path="$python_path:$CLOTHING_TEST_PYTHONPATH"
fi

cd "$checkout"
case "$out/" in "$checkout/"*) echo 'Output directory must be outside the checkout' >&2; exit 2;; esac
if [[ -e "$out" || -n "$(git status --porcelain)" ]]; then
    echo 'Use a fresh output directory and a clean checkout' >&2
    exit 2
fi
"$python_bin" - "$here/pins.json" <<'PY'
import json
import subprocess
import sys

with open(sys.argv[1]) as source:
    pins = json.load(source)
for component, target in (("head", "HEAD"), ("tree", "HEAD^{tree}"), ("dist", "HEAD:dist")):
    actual = subprocess.check_output(["git", "rev-parse", target], text=True).strip()
    if actual != pins[component]:
        raise SystemExit(f"Unexpected {component}: {actual}. Expected {pins[component]}.")
PY

mkdir -p "$out/home"
cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
test_alias=tests/test_local_clothing_archive_39.py
ln -s "$here/replay.py" "$test_alias"
trap 'unlink "$test_alias"' EXIT
env -i HOME="$out/home" PATH="$PATH" GATE=1 LD_PRELOAD="$out/loopback.so" \
    PACKAGING_QA_OUT="$out" CLOTHING_REFERENCES="$references" CLOTHING_HISTORICAL="$historical" PYTHONPATH="$python_path" \
    PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -q -p no:cacheprovider --tb=short \
    --basetemp="$out/pytest" --junitxml="$out/browser.xml" "$test_alias" 2>&1 | tee "$out/browser.log"
