#!/usr/bin/env bash
set -euo pipefail
umask 077
mode=${1:?Specify dry or live}
case "$mode" in dry|live) ;; *) exit 64 ;; esac
fixture=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${CRT_VISION_CHECKOUT:?Provide the exact clean ComfyArt checkout}")
output=$(realpath -m "${2:?Specify an unused output directory}")
asset=$(realpath -e "${3:?Provide the archived fitted PNG}")
qa_python=${CRT_VISION_PYTHON:-python3}
extra=${CRT_VISION_EXTRA_PYTHONPATH:-}
test ! -e "$output"
if [[ "$mode" == live ]]; then
    test "${CRT_VISION_REFINE_LIVE:-}" = yes
    test ! -e "$fixture/live-attempt.json"
fi
cd "$repo"
test -z "$(git status --porcelain)"
mkdir -m 700 "$output"
temp_dir=$(mktemp -d /tmp/comfyart-vision-refine.XXXXXX)
trap 'rm -r -- "$temp_dir"' EXIT
export PYTHONPATH="$repo:$repo/..:$repo/tests${extra:+:$extra}"
export PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1
export CRT_VISION_MODE="$mode" CRT_VISION_SOURCE="$asset" CRT_VISION_OUT="$output" TMPDIR="$temp_dir"
args=(-m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short --basetemp="$temp_dir/pytest"
      --junitxml="$output/browser.xml" "$fixture/test_vision.py")
if [[ "$mode" == dry ]]; then
    loopback="$fixture/loopback.c"
    cc -shared -fPIC "$loopback" -o "$temp_dir/loopback.so" -ldl
    env -i PATH="$PATH" GATE=1 COMFYART_LLM_USD_GATE=1 LD_PRELOAD="$temp_dir/loopback.so" PYTHONPATH="$PYTHONPATH" \
        CRT_VISION_MODE="$mode" CRT_VISION_SOURCE="$asset" CRT_VISION_OUT="$output" TMPDIR="$temp_dir" \
        PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
        "$qa_python" "${args[@]}" 2>&1 | tee "$output/browser.log"
else
    unset GATE LD_PRELOAD WAVESPEED_API_KEY WAVESPEED_BASE_URL REPLICATE_API_TOKEN COMFYART_LOCAL_LLM_API_KEY
    export COMFYART_LLM_USD_GATE=1
    "$qa_python" "${args[@]}" 2>&1 |
        "$qa_python" -u -c 'import os,sys
secret=os.environ.get("DEEPSEEK_API_KEY")
for line in sys.stdin:
    print(line.replace(secret,"[redacted]") if secret else line,end="",flush=True)' |
        tee "$output/browser.log"
fi
