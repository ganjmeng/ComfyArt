#!/usr/bin/env bash
set -euo pipefail
umask 077
mode=${1:?Use dry, authority, or live}
case "$mode" in dry|authority|live) ;; *) exit 64 ;; esac
root=$(cd "$(dirname "$0")" && pwd)
fixture=/workspace/scratch/comfyart-1111-packaging-qa/current-publish/qa/product-packaging-native-befc01b
output=$(realpath -m "${PACKAGING_QA_OUT:?Provide a fresh private output directory}")
test ! -e "$output"
qa_python=/workspace/.comfyart-test/bin/python
if [[ "$mode" != authority ]]; then
    git diff --quiet && git diff --cached --quiet
    "$qa_python" - "$fixture/pins.json" <<'PY'
import json, subprocess, sys
pin = json.load(open(sys.argv[1]))
assert pin["head"] == "befc01bd07e4ad4b7dd70d3460183d5bf9bd2787"
assert pin["dist"] == "d09c118b3c2981d19cedaa551082cdbf3fa68e87"
assert subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines() == [pin[k] for k in ("head", "tree", "dist")]
PY
    alias_test=tests/test_packaging_authorized_browser_replay.py
    [[ ! -e "$alias_test" && ! -L "$alias_test" ]]
    ln -s "$root/browser.py" "$alias_test"
    trap 'test ! -L "$alias_test" || unlink "$alias_test"' EXIT
fi
mkdir -m 700 -p "$output/home"
if [[ "$mode" != live ]]; then
    mkdir -m 700 "$output/ledger"
    cc -shared -fPIC "$fixture/fixture/loopback.c" -o "$output/loopback.so" -ldl
else
    test "${PACKAGING_LIVE_AUTHORIZED:-}" = yes
    test -r /workspace/.comfyart-private/providers.env
    live_id=${PACKAGING_CASE_ID:?Provide a fresh case ID}
    [[ "$live_id" =~ ^[a-zA-Z0-9_-]+$ ]]
    exec 9>"$root/live-state-befc01b.lock"
    flock -n 9
    live_ledger="$root/live-state-befc01b-$live_id"
    for prior in "$root"/live-state-befc01b*; do
        [[ -d "$prior" ]] || continue
        test ! -e "$prior/case.json" || test -e "$prior/parked.json"
        test -z "$(find "$prior" -maxdepth 1 -type f \( -name '*-attempt.json' -o -name '*-task.json' -o -name 'quote-*.json' \) -print -quit)"
    done
    mkdir -m 700 "$live_ledger"
    set -a
    source /workspace/.comfyart-private/providers.env
    set +a
    unset GATE LD_PRELOAD WAVESPEED_BASE_URL COMFYART_LOCAL_LLM_API_KEY COMFYART_LLM_USD_GATE REPLICATE_API_TOKEN KIE_API_KEY
fi
extra=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
python_path="$PWD:$PWD/..:$root:$fixture/fixture:$extra"
if [[ "$mode" == authority ]]; then
    env -i HOME="$output/home" PATH="$PATH" PYTHONPATH="$root" GATE=1 LD_PRELOAD="$output/loopback.so" \
        PYTHONDONTWRITEBYTECODE=1 "$qa_python" -m pytest -q "$root/test_authority.py" "$root/test_intake.py" \
        -o "cache_dir=$output/cache" --basetemp="$output/pytest" --junitxml="$output/authority.xml" |
        tee "$output/authority.log"
elif [[ "$mode" == dry ]]; then
    env -i HOME="$output/home" PATH="$PATH" PYTHONPATH="$python_path" GATE=1 LD_PRELOAD="$output/loopback.so" \
        PACKAGING_CASE="$fixture/fixture/frozen-case.json" PACKAGING_CASE_LEDGER="$output/ledger" \
        PACKAGING_QA_OUT="$output" PACKAGING_QA_PINS="$fixture/pins.json" PACKAGING_QA_ARCHIVE_DIR="$fixture/inputs" \
        PACKAGING_DRY_CARD="${PACKAGING_DRY_CARD:-archive}" \
        COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 PACKAGING_LIVE_MODE=dry \
        "$qa_python" -m pytest -q --tb=short "$alias_test::test_packaging_dry" \
        -o "cache_dir=$output/cache" --basetemp="$output/pytest" --junitxml="$output/browser.xml" 2>&1 |
        tee "$output/browser.log"
else
    export HOME="$output/home" PYTHONPATH="$python_path" PACKAGING_LIVE_MODE=live
    export PACKAGING_QA_OUT="$output" PACKAGING_CASE_LEDGER="$live_ledger" PACKAGING_CASE_ID="$live_id"
    export PACKAGING_CASE="$fixture/fixture/frozen-case.json" PACKAGING_QA_PINS="$fixture/pins.json"
    export PACKAGING_QA_ARCHIVE_DIR="$fixture/inputs" COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1
    "$qa_python" -m pytest -q --tb=short "$alias_test::test_packaging_live" \
        -o "cache_dir=$output/cache" --basetemp="$output/pytest" 2>&1 |
        "$qa_python" -u "$root/authority.py" | tee "$output/browser.log"
fi
