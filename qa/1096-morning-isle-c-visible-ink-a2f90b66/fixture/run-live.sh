#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(dirname "$here")
repo=$(realpath -e "${1:?Exact a2f90b66 checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
mode=${3:?simulate or live}
python=/workspace/.comfyart-test/bin/python
repin=/workspace/scratch/comfyart-1096-official-quote-repin
native=/workspace/scratch/comfyart-1096-replay/publish-3a0
transport=/workspace/scratch/comfyart-1109-sona-official-quote
review=/workspace/scratch/comfyart-1096-label-repair-review
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
head=$(GIT_NO_LAZY_FETCH=1 "$python" -B "$repin/verify_candidate.py" "$repo" "$root/pins.json")
plan_hash=$(sha256sum "$root/plan.json" | cut -d' ' -f1)
case "$mode" in
  live)
    test "${LABEL_LIVE_APPROVED:-}" = yes
    auth=$(realpath -e "${MORNING_AUTH_FILE:?Protected auth file path}")
    marker="$root/paid-c-visible-ink-attempt.$head.$plan_hash"
    max_usd=${LABEL_MAX_USD:?Explicit supplier price cap}
    test ! -e "$marker"
    ;;
  simulate)
    marker="$out/loopback-attempt.json"
    max_usd=$(jq -er '.price_usd' "$root/official-01/evidence.json")
    ;;
  *) exit 2 ;;
esac
tmp=$(mktemp -d /dev/shm/comfyart-morning-guarded-inpaint.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
case "$mode" in
  live) boundary=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" LABEL_LIVE_APPROVED=yes) ;;
  simulate)
    cc -shared -fPIC -O2 "$native/loopback.c" -o "$tmp/loopback.so" -ldl
    boundary=(GATE=1 LD_PRELOAD="$tmp/loopback.so")
    ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${boundary[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$root:$native:$repin:$transport:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  LABEL_MODE="$mode" LABEL_OUT="$out" LABEL_PLAN="$root/plan.json" LABEL_PINS="$root/pins.json" \
  LABEL_QUOTE="$root/official-01/evidence.json" LABEL_ATTEMPT="$marker" LABEL_MAX_USD="$max_usd" \
  LABEL_APPROVED_SELECTION="$root/selection-c.json" LABEL_PIXEL_VERIFIER="$review/verify_label_pixels.py" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_mask_live.py" 2>&1 | tee "$out/browser.log"
