#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
parent=$(dirname "$here")
scratch=$(dirname "$parent")
repo=$(realpath "$parent/ComfyArt")
alpha="$scratch/comfyart-1122-transparent-anchor/official-cutout/live-01/supplier-original.png"
quote_fence="$scratch/comfyart-1109-sona-official-quote"
python=/workspace/.comfyart-test/bin/python
mode="${1:?dry or official}"
[[ $# == 1 && "$mode" =~ ^(dry|official)$ ]]
out="$here/quote-$mode-01"
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = 2fe247ad750723f6146eb7894f428f56a6b3918e
case_sha=$(sha256sum "$here/fixture/cases.json")
marker="$here/splash-price-attempt.${case_sha%% *}.$mode.json"
test ! -e "$marker"
tmp=$(mktemp -d /tmp/ca1122splashquote.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
if [[ $mode == official ]]; then
  [[ ${SPLASH_WALLET_WINDOW_CLEARED:-no} == yes ]]
  test -s "$here/quote-dry-01/0-cancel/receipt.json"
  auth=$(realpath -e "${XINGQIONG_AUTH_FILE:?Protected provider auth path}")
  boundary=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
else
  cc -shared -fPIC -O2 "$here/fixture/loopback.c" -o "$tmp/guard.so" -ldl
  boundary=(GATE=1 LD_PRELOAD="$tmp/guard.so")
fi
mkdir -m 700 "$out" "$tmp/home"
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${boundary[@]}"   GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GAME_CHROMIUM=/usr/bin/chromium   GAME_STAGE_TWO_PREFLIGHT_MODE="$mode" GAME_STAGE_TWO_EVIDENCE="$out" GAME_STAGE_TWO_ALPHA="$alpha" GAME_STAGE_TWO_PRICE_MARKER="$marker"   GAME_STAGE_TWO_PROOF_SOURCE_GENERATION="$scratch/comfyart-1122-transparent-anchor/official-live/checked-stage-one-receipt.json"   GAME_STAGE_TWO_PROOF_ANCHOR_CUTOUT="$scratch/comfyart-1122-transparent-anchor/official-cutout/live-01/receipt.json"   GAME_STAGE_TWO_PROOF_SPLASH_START="$parent/native-02/0-start/receipt.json"   GAME_STAGE_TWO_PROOF_SPLASH_CANCEL="$parent/native-02/0-cancel/receipt.json"   PYTHONPATH="$repo/tests:$repo:$repo/..:$here/fixture:$quote_fence:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages"   "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider   --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/fixture/test_native_derivative.py"   2>&1 | tee "$out/browser.log"
