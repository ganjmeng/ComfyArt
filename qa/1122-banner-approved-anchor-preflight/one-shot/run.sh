#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
parent=$(dirname "$here")
scratch=$(dirname "$parent")
repo=$(realpath "$parent/lease-candidate/ComfyArt")
archive="$scratch/comfyart-911-frozen-evidence"
alpha="$archive/qa/1122-xingqiong-real-alpha-3052e0ff"
splash="$archive/qa/1122-real-hidream-splash-8a63b236"
lovart="$archive/911/lovart-ai/game-art/originals"
quote_fence="$scratch/comfyart-1109-sona-official-quote"
release_lib="$scratch/comfyart-1092-kigu-after-clean-scene/release-fixture"
one_job="$scratch/comfyart-1096-one-job-dry"
catalog="$scratch/comfyart-911-splash-composition/official-catalog-probe.json"
prior="$parent/lease-preflight/quote-official-01/0-cancel/receipt.json"
contract="$here/fixture/release-contract.json"
python=/workspace/.comfyart-test/bin/python
mode="${1:?dry or live}"
[[ $# == 1 && "$mode" =~ ^(dry|live)$ ]]
out="$here/$mode-01"
test ! -e "$out"
test ! -e "$here/live-01"
test -s "$repo/dist/index.html"
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = "$(jq -r '.pins[0]' "$contract")"
test "$(sha256sum "$contract" | cut -d ' ' -f 1)" = 3a51dfcd7739c372a7af759f8b3a5e0150f5c404bdecbbdeb6cccbd1efd1d1c9
case_sha=$(sha256sum "$here/fixture/cases.json")
marker="$here/banner-submit.${case_sha%% *}.$mode.json"
for prefix in "$marker" "$marker.price" "$marker.reprice" "$marker.upload" "$marker.uploaded" "$marker.attempt" "$marker.accepted"; do
  test ! -e "$prefix"
done
if find "$here" -maxdepth 1 -name 'banner-submit.*.live.json*' -print -quit | grep -q .; then
  exit 19
fi
tmp=$(mktemp -d /tmp/ca1122banneronce.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
if [[ $mode == live ]]; then
  [[ ${BANNER_PAID_AUTHORIZED:-no} == yes && ${BANNER_WALLET_LANE_RELEASED:-no} == yes ]]
  [[ ${BANNER_EXPECTED_OPENING_USD:-unset} =~ ^[0-9]+(\.[0-9]{1,8})?$ ]]
  "$python" - "$here/dry-01/0-start/receipt.json" "$contract" <<'PY'
import json
import sys
from decimal import Decimal
from pathlib import Path
receipt, contract = [json.loads(Path(p).read_bytes()) for p in sys.argv[1:]]
assert receipt["verified"] and receipt["mode"]=="dry" and receipt["synthetic"]
assert receipt["opening_matches_reconciled_wallet"] and receipt["native_flow_complete"]
assert receipt["provider_uploads"]==receipt["provider_submits"]==1 and receipt["later_submits"]==0
assert receipt["actual_pixels"]==contract["target_pixels"] and receipt["exact_png_verified"]
assert receipt["source_sha256"]==contract["source_sha256"] and receipt["pins"]==contract["pins"]
assert receipt["official_cancel_receipt_sha256"]==contract["verified_official_cancel_receipt_sha256"]
assert Decimal(receipt["external_cost_usd"])==0 and Decimal(receipt["new_native_quote_usd"])==Decimal("0.04")
assert receipt["long_wait_seconds"]>=contract["long_wait_seconds"] and receipt["successful_lease_renewals"]>=4
PY
  auth=$(realpath -e "${XINGQIONG_AUTH_FILE:?Protected provider auth path}")
  boundary=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" GAME_BANNER_EXPECTED_OPENING="$BANNER_EXPECTED_OPENING_USD")
else
  cc -shared -fPIC -O2 "$here/fixture/loopback.c" -o "$tmp/guard.so" -ldl
  boundary=(GATE=1 LD_PRELOAD="$tmp/guard.so" GAME_BANNER_EXPECTED_OPENING=10)
fi
mkdir -m 700 "$out" "$tmp/home"
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${boundary[@]}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GAME_CHROMIUM=/usr/bin/chromium \
  GAME_BANNER_MODE="$mode" GAME_STAGE_TWO_PREFLIGHT_MODE=dry GAME_STAGE_TWO_EVIDENCE="$out" \
  GAME_STAGE_TWO_ALPHA="$alpha/supplier-original.png" GAME_BANNER_MEDIA_MARKER="$marker" GAME_BANNER_CANCEL_RECEIPT="$prior" \
  GAME_STAGE_TWO_PROOF_SOURCE_GENERATION="$archive/qa/1122-xingqiong-real-rgb-source-3052e0ff/checked-stage-one-receipt.json" \
  GAME_STAGE_TWO_PROOF_ANCHOR_CUTOUT="$alpha/checked-cutout-receipt.json" \
  GAME_STAGE_TWO_PROOF_SPLASH_PROVIDER_HOLD="$splash/receipt.json" \
  GAME_STAGE_TWO_PROOF_SPLASH_NATIVE_LAYOUT="$splash/layout-receipt.json" \
  GAME_STAGE_TWO_LOVART_BANNER="$lovart/turn2-02.png" GAME_STAGE_TWO_LOVART_ANCHOR="$lovart/turn2-01.png" \
  GAME_STAGE_TWO_ARCHIVED_CATALOG="$catalog" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here/fixture:$parent/lease-preflight/fixture:$quote_fence:$release_lib:$one_job:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/fixture/test_native_banner_once.py" \
  2>&1 | tee "$out/browser.log"
