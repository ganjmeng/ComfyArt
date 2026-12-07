#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
mode=${1:?Use quote or live}
case "$mode" in quote|live) ;; *) exit 64 ;; esac
checkout=$(realpath -e "${PHOTO_SPLIT_CHECKOUT:?Set the exact clean ComfyArt worktree}")
evidence=$(realpath -e "${PHOTO_SPLIT_EVIDENCE_ROOT:?Set the review-assets worktree}")
out=$(realpath -m "${2:?Specify an unused receipt directory}")
test ! -e "$out"
test -n "${WAVESPEED_API_KEY:-}"
test -n "${HTTPS_PROXY:-}"
if [[ "$mode" == live ]]; then
    test "${PHOTO_SPLIT_MEDIA_AUTHORIZED:-}" = yes
fi
cd "$checkout"
test -z "$(git status --porcelain)"
mkdir -m 700 "$out"
tmp=$(mktemp -d /tmp/comfyart-photo-split-live.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
frozen="$evidence/qa/1192-photo-split-native-9cf4b30f"
shared="$evidence/qa/product-packaging-native-befc01b/fixture"
qa_python=${PHOTO_SPLIT_PYTHON:-python3}
extra=${PHOTO_SPLIT_EXTRA_PYTHONPATH:-}
export PYTHONPATH="$fixture:$checkout:$checkout/..:$checkout/tests:$frozen:$shared${extra:+:$extra}"
export PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1
export PHOTO_SPLIT_LIVE_MODE="$mode" PHOTO_SPLIT_CHROMIUM=${PHOTO_SPLIT_CHROMIUM:-/usr/bin/chromium}
export PACKAGING_QA_OUT="$out" PHOTO_SPLIT_PIN=$(cat "$frozen/PIN.json")
export PHOTO_SPLIT_ARCHIVE="${PHOTO_SPLIT_LOVART_ROOT:-$evidence/911/lovart-ai/photo-split-poster}"
export TMPDIR="$tmp"
unset GATE LD_PRELOAD WAVESPEED_BASE_URL DEEPSEEK_BASE_URL REPLICATE_API_TOKEN COMFYART_LOCAL_LLM_API_KEY
"$qa_python" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short --basetemp="$tmp/pytest" \
    --junitxml="$out/browser.xml" "$fixture/test_photo_split_live.py" 2>&1 |
    "$qa_python" -u -c 'import os,re,sys
secret=os.environ.get("WAVESPEED_API_KEY")
for line in sys.stdin:
    if secret:
        line=line.replace(secret,"[redacted]")
    print(re.sub(r"(https?://[^\s\x27\x22]+?)\?[^\s\x27\x22]+",r"\1?[redacted]",line),end="",flush=True)' |
    tee "$out/browser.log"
