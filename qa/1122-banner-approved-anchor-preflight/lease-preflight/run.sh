#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$(dirname "$here")")
repo=${BANNER_REPO:-"$scratch/comfyart-1122-banner/lease-candidate/ComfyArt"}
repo=$(realpath "$repo")
archived="$scratch/comfyart-911-frozen-evidence"
source_root="$archived/qa/1122-xingqiong-real-alpha-3052e0ff"
old_splash="$archived/qa/1122-real-hidream-splash-8a63b236"
lovart="$archived/911/lovart-ai/game-art/originals"
quote_fence="$scratch/comfyart-1109-sona-official-quote"
test_python=/workspace/.comfyart-test/bin/python
test_deps=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
mode=${1:?dry, wire or official}
[[ $# == 1 && "$mode" =~ ^(dry|wire|official)$ ]]
fixture_mode=$mode
wire=()
if [[ $mode == wire ]]; then
  fixture_mode=dry
  wire=(GAME_STAGE_TWO_WIRE_ONLY=1)
fi

out="$here/quote-$mode-${BANNER_CAPTURE_SEQ:-01}"
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = "$(jq -r .candidate "$here/fixture/cases.json")"
test -s "$repo/dist/index.html"
fixture_digest=$(sha256sum "$here/fixture/cases.json")
marker="$here/banner-price-attempt.${fixture_digest%% *}.$mode.json"
test ! -e "$marker"
tmp=$(mktemp -d /tmp/ca1122banner.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
if [[ $mode == official ]]; then
  [[ ${BANNER_PRICE_ONLY_ALLOWED:-no} == yes ]]
  jq -e --arg case "${fixture_digest%% *}" '.verified and .mode=="dry" and .scenario_sha256==$case and .spend_usd=="0" and .external_media_submits==0 and .external_media_uploads==0' \
    "$here/quote-dry-${BANNER_DRY_SEQ:-01}/0-cancel/receipt.json" >/dev/null
  auth=$(realpath -e "${BANNER_AUTH_FILE:?Protected provider auth path}")
  boundary=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
else
  cc -shared -fPIC -O2 "$here/fixture/loopback.c" -o "$tmp/guard.so" -ldl
  boundary=(GATE=1 LD_PRELOAD="$tmp/guard.so")
fi
mkdir -m 700 "$out" "$tmp/home"
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${boundary[@]}" "${wire[@]}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GAME_CHROMIUM=/usr/bin/chromium \
  GAME_STAGE_TWO_PREFLIGHT_MODE="$fixture_mode" GAME_STAGE_TWO_EVIDENCE="$out" \
  GAME_STAGE_TWO_ALPHA="$source_root/supplier-original.png" GAME_STAGE_TWO_PRICE_MARKER="$marker" \
  GAME_STAGE_TWO_PROOF_SOURCE_GENERATION="$archived/qa/1122-xingqiong-real-rgb-source-3052e0ff/checked-stage-one-receipt.json" \
  GAME_STAGE_TWO_PROOF_ANCHOR_CUTOUT="$source_root/checked-cutout-receipt.json" \
  GAME_STAGE_TWO_PROOF_SPLASH_PROVIDER_HOLD="$old_splash/receipt.json" \
  GAME_STAGE_TWO_PROOF_SPLASH_NATIVE_LAYOUT="$old_splash/layout-receipt.json" \
  GAME_STAGE_TWO_LOVART_BANNER="$lovart/turn2-02.png" GAME_STAGE_TWO_LOVART_ANCHOR="$lovart/turn2-01.png" \
  GAME_STAGE_TWO_ARCHIVED_CATALOG="$scratch/comfyart-911-splash-composition/official-catalog-probe.json" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here/fixture:$quote_fence:$test_deps" \
  "$test_python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no \
  "$here/fixture/test_native_derivative.py" 2>&1 | tee "$out/browser.log"
