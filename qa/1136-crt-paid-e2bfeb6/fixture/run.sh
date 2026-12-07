#!/usr/bin/env bash
set -euo pipefail
umask 077
mode=${1:?Specify dry, replay or live}
case "$mode" in dry|replay|live) ;; *) exit 64 ;; esac
root=$(cd "$(dirname "$0")" && pwd)
output=$(realpath -m "${2:?Specify an unused scratch output path}")
test ! -e "$output"
checkout=$(realpath -e -- "${COMFYART:?Use the pinned product checkout named ComfyArt}")
shared="$root/shared"
python=$(command -v "${COMFYART_QA_PYTHON:-python3}")
extra=${COMFYART_QA_PYTHONPATH:-}
export CRT_LOVART_ORIGINAL=$(realpath -e -- "${CRT_LOVART_ORIGINAL:?Provide the frozen Lovart PNG}")
cd "$checkout"
git diff --quiet && git diff --cached --quiet
mkdir -m 700 -p "$output"
export PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$root:$shared:$extra"
export PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_QA_OUT="$output" POSTER_MODE="$mode"
args=(-m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short --basetemp="$output/pytest" --junitxml="$output/browser.xml")
if [[ "$mode" != live ]]; then
    if [[ "$mode" == replay ]]; then
        tests=("$root/test_still.py::test_native_paid_replay")
    else
        tests=("$root/test_still.py::test_native_dry" "$root/test_still.py::test_paid_boundary" "$root/test_still.py::test_transport_latch")
    fi
    cc -shared -fPIC "$shared/loopback.c" -o "$output/loopback.so" -ldl
    env -i PATH="$PATH" PYTHONPATH="$PYTHONPATH" GATE=1 LD_PRELOAD="$output/loopback.so" \
        CRT_LOVART_ORIGINAL="$CRT_LOVART_ORIGINAL" POSTER_MODE=dry POSTER_QA_OUT="$output" STILL_OFFLINE_CASE="$mode" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
        "$python" "${args[@]}" "${tests[@]}" 2>&1 | tee "$output/browser.log"
else
    test "${STILL_LIVE_AUTHORIZED:-}" = yes
    test -d "${STILL_DRY_EVIDENCE:?Set the successful dry output directory}"
    test ! -e "$root/media-attempted.json"
    test -n "${WAVESPEED_API_KEY:-}" && test -n "${DEEPSEEK_API_KEY:-}"
    export POSTER_CASE_MAX_USD="${STILL_CASE_MAX_USD:?Set existing approved case maximum}"
    POSTER_MEDIA_RESERVE_USD=$("$python" -c 'import json,sys
routes=json.load(open(sys.argv[1]))["output"]["routes"]
print(max(route["observed_quote_usd"] for route in routes.values()))' "$root/CASE.json")
    export POSTER_MEDIA_RESERVE_USD
    unset GATE LD_PRELOAD WAVESPEED_BASE_URL DEEPSEEK_BASE_URL COMFYART_LOCAL_LLM_API_KEY COMFYART_LLM_USD_GATE POSTER_PRIOR_MEDIA_USD POSTER_PRIOR_PLANNER_USD AURA_CONTINUATION_DIR
    "$python" "${args[@]}" "$root/test_still.py::test_native_live" 2>&1 |
        "$python" -u -c 'import os,re,sys
for line in sys.stdin:
    for key in ("WAVESPEED_API_KEY","DEEPSEEK_API_KEY","REPLICATE_API_TOKEN"):
        secret=os.environ.get(key)
        if secret:
            line=line.replace(secret,"[redacted]")
    print(re.sub(r"(https?://[^\s\x27\x22]+?)\?[^\s\x27\x22]+",r"\1?[redacted]",line),end="",flush=True)' |
        tee "$output/browser.log"
fi
