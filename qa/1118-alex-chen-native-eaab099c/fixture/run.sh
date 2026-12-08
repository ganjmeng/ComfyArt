#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd)
packaged_qa=$(dirname "$(dirname "$here")")
if [[ -f "$packaged_qa/product-packaging-native-befc01b/fixture/loopback.c" ]]; then
    default_qa="$packaged_qa"
else
    default_qa=/workspace/scratch/comfyart-911-frozen-evidence/qa
fi
qa_root=$(realpath -e "${LINKEDIN_QA_ROOT:-$default_qa}")
pins=$(realpath -e "${LINKEDIN_PINS:-$here/pins.json}")
checkout=$(realpath -e "${LINKEDIN_CHECKOUT:-$PWD}")
out=$(realpath -m "${1:?Pass a fresh output directory outside the checkout}")
quote_mode=${LINKEDIN_QUOTE_MODE:-}
marker=${LINKEDIN_OFFICIAL_MARKER:-$here/official-price-dispatched}
shared=$(realpath -e "${LINKEDIN_LOOPBACK_FIXTURE_DIR:-$qa_root/product-packaging-native-befc01b/fixture}")
archives_root=$(dirname "$qa_root")
references=$(realpath -e "${LINKEDIN_REFERENCES:-$archives_root/911/lovart-ai/linkedin-banner}")
python_bin=$(command -v "${LINKEDIN_QA_PYTHON:-python3}")
python_path="$checkout:$(dirname "$checkout"):$shared"
if [[ -n ${LINKEDIN_TEST_PYTHONPATH:-} ]]; then
    python_path="$python_path:$LINKEDIN_TEST_PYTHONPATH"
fi

cd "$checkout"
case "$out/" in "$checkout/"*) echo 'Output directory must be outside the checkout' >&2; exit 2;; esac
if [[ -e "$out" || -n "$(git status --porcelain)" ]]; then
    echo 'Use a fresh output directory and a clean checkout' >&2
    exit 2
fi
"$python_bin" - "$pins" <<'PY'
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
args=("${@:2}")
case "$quote_mode" in
    ""|fenced-dry|one-board-dry)
        cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
        net=(GATE=1 LD_PRELOAD="$out/loopback.so")
        ;;
    official)
        test "${#args[@]}" -eq 0
        test ! -e "$marker"
        auth=$(realpath -e "${LINKEDIN_AUTH_FILE:?Supply the protected credential file path}")
        net=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
        ;;
    *) exit 2 ;;
esac
if [[ "$quote_mode" == one-board-dry ]]; then
    guard=$(realpath -e "${LINKEDIN_ONE_BOARD_GUARD:-$qa_root/1096-morning-isle-paid-structured-a2f90b66/fixture}")
    receipt=$(realpath -e "${LINKEDIN_OFFICIAL_QUOTE:?Verified same-pin canceled quote receipt}")
    python_path="$python_path:$here:$guard"
    args=(-k direction-hold)
elif [[ -n "$quote_mode" ]]; then
    transport=$(realpath -e "${LINKEDIN_QUOTE_TRANSPORT:-$qa_root/1092-kigu-archived-after-replay-649c5773/support/quote}")
    python_path="$python_path:$here:$transport"
    args=(-k board-cancel)
fi
test_alias=tests/test_local_linkedin_frozen_37.py
ln -s "$here/replay.py" "$test_alias"
trap 'unlink "$test_alias"' EXIT
env -i HOME="$out/home" PATH="$PATH" "${net[@]}" LINKEDIN_QUOTE_MODE="$quote_mode" LINKEDIN_OFFICIAL_MARKER="$marker" \
    LINKEDIN_OFFICIAL_QUOTE="${receipt:-}" LINKEDIN_RESULT_DELAY="${LINKEDIN_RESULT_DELAY:-0}" \
    PACKAGING_QA_OUT="$out" LINKEDIN_PINS="$pins" LINKEDIN_REFERENCES="$references" PYTHONPATH="$python_path" \
    PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -q -p no:cacheprovider --tb=short \
    --basetemp="$out/pytest" --junitxml="$out/browser.xml" "$test_alias" "${args[@]}" 2>&1 | tee "$out/browser.log"
