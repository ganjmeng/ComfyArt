#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact a2f90b66 checkout}")
plan=$(realpath -e "${2:?Reviewed source and mask plan}")
out=$(realpath -m "${3:?Fresh evidence directory}")
mode=${4:?dry or official}
python=/workspace/.comfyart-test/bin/python
repin=/workspace/scratch/comfyart-1096-official-quote-repin
native=/workspace/scratch/comfyart-1096-replay/publish-3a0
transport=/workspace/scratch/comfyart-1109-sona-official-quote
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
head=$(GIT_NO_LAZY_FETCH=1 "$python" -B "$repin/verify_candidate.py" "$repo" "$here/pins.json")
plan_hash=$(sha256sum "$plan" | cut -d' ' -f1)
case "$mode" in
  official)
    dry=$(realpath -e "${5:?Successful dry native receipt}")
    "$python" -B "$here/verify_dry.py" "$here/pins.json" "$dry" "$plan_hash"
    auth=$(realpath -e "${MORNING_AUTH_FILE:?Protected auth file path}")
    test ! -e "$here/official-price-dispatched.$head.$plan_hash"
    ;;
  dry) ;;
  *) exit 2 ;;
esac
tmp=$(mktemp -d /dev/shm/comfyart-morning-label-mask.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
case "$mode" in
  official) boundary=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}") ;;
  dry)
    cc -shared -fPIC -O2 "$native/loopback.c" -o "$tmp/loopback.so" -ldl
    boundary=(GATE=1 LD_PRELOAD="$tmp/loopback.so")
    ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${boundary[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$native:$repin:$transport:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  LABEL_MODE="$mode" LABEL_OUT="$out" LABEL_PLAN="$plan" LABEL_PINS="$here/pins.json" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_mask_quote.py" \
  2>&1 | tee "$out/browser.log"
