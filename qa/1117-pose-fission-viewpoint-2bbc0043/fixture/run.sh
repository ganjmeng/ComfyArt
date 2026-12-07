#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
mode=${1:?Use dry, replay, quote or live}
case "$mode" in dry|replay|quote|live) ;; *) exit 64 ;; esac
checkout=$(realpath -e "${POSE_QA_CHECKOUT:?Set the clean pinned ComfyArt checkout}")
evidence=$(realpath -e "${POSE_QA_EVIDENCE_ROOT:?Set the evidence checkout}")
output=$(realpath -m "${2:?Specify a new output directory}")
qa_python=${POSE_QA_PYTHON:-python3}
extra=${POSE_QA_EXTRA_PYTHONPATH:-}
shared="$evidence/qa/product-packaging-native-befc01b/fixture"
test ! -e "$output"
cd "$checkout"
test -z "$(git status --porcelain)"
mkdir -m 700 "$output"
temp_dir=$(mktemp -d "${POSE_QA_TMP_BASE:-/tmp}/pose-fission-35.XXXXXX")
trap 'rm -r -- "$temp_dir"' EXIT
export PYTHONPATH="$fixture:$checkout:$checkout/..:$checkout/tests:$shared${extra:+:$extra}"
export PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1
export POSE_QA_MODE="$mode" PACKAGING_QA_OUT="$output" TMPDIR="$temp_dir"
export POSE_CHROMIUM=${POSE_QA_CHROMIUM:-/usr/bin/chromium}
export POSE_FROZEN_SOURCE=$(realpath -e "${POSE_QA_SOURCE:-$evidence/911/lovart-ai/pose-fission/input/person-input.png}")
args=(-m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short
      --basetemp="$temp_dir/pytest" --junitxml="$output/browser.xml" "$fixture/test_pose_fission_native.py")
if [[ "$mode" == dry || "$mode" == replay ]]; then
    if [[ "$mode" == replay ]]; then POSE_QA_REPLAY=$(realpath -e "${POSE_QA_REPLAY:?Set the paid originals directory}"); fi
    cc -shared -fPIC "$shared/loopback.c" -o "$temp_dir/loopback.so" -ldl
    env -i PATH="$PATH" GATE=1 LD_PRELOAD="$temp_dir/loopback.so" PYTHONPATH="$PYTHONPATH" TMPDIR="$TMPDIR" \
        POSE_QA_MODE="$mode" PACKAGING_QA_OUT="$output" POSE_CHROMIUM="$POSE_CHROMIUM" POSE_FROZEN_SOURCE="$POSE_FROZEN_SOURCE" \
        POSE_QA_REPLAY="${POSE_QA_REPLAY:-}" \
        PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
        "$qa_python" "${args[@]}" 2>&1 | tee "$output/browser.log"
else
    test -n "${WAVESPEED_API_KEY:-}"
    test -n "${HTTPS_PROXY:-}"
    if [[ "$mode" == live ]]; then test "${POSE_MEDIA_AUTHORIZED:-}" = yes; fi
    unset GATE LD_PRELOAD WAVESPEED_BASE_URL DEEPSEEK_BASE_URL REPLICATE_API_TOKEN COMFYART_LOCAL_LLM_API_KEY
    "$qa_python" "${args[@]}" 2>&1 |
       "$qa_python" -u -c 'import os,re,sys
secret=os.environ.get("WAVESPEED_API_KEY")
for line in sys.stdin:
    if secret:
        line=line.replace(secret,"[redacted]")
    print(re.sub(r"(https?://[^\s\x27\x22]+?)\?[^\s\x27\x22]+",r"\1?[redacted]",line),end="",flush=True)' |
       tee "$output/browser.log"
fi
