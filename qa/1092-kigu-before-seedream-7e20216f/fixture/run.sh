#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$here")
anchor="$scratch/comfyart-1092-kigu-before-real-anchor"
mode=${1:?Specify simulate or live}
out=$(realpath -m "${2:?Fresh durable evidence directory}")
[[ $# == 2 ]]
repo=$(realpath -e "${BEFORE_AFTER_CHECKOUT:-$scratch/comfyart-shared-exact-image-edit/draft/ComfyArt}")
native=${BEFORE_AFTER_HARNESS:-$scratch/comfyart-1092-upload-replay}
source=$(realpath -e "${BEFORE_AFTER_SOURCE:-$scratch/comfyart-1092-kigu-after-clean-scene/live-after-01/supplier-original.jpg}")
scenario=$(realpath -e "${BEFORE_AFTER_SCENARIO:-$here/fixture/scenario-seedream-a83c6eb0.json}")
python=${BEFORE_AFTER_QA_PYTHON:-/workspace/.comfyart-test/bin/python}
transport=${BEFORE_AFTER_TRANSPORT_DIR:-$scratch/comfyart-1092-kigu-before-transport}
quote_guard=${BEFORE_AFTER_QUOTE_GUARD_DIR:-$scratch/comfyart-1109-sona-official-quote}
release_helper=${BEFORE_AFTER_RELEASE_HELPER_DIR:-$scratch/comfyart-1092-kigu-after-clean-scene/release-fixture}
job_guard=${BEFORE_AFTER_JOB_GUARD_DIR:-$scratch/comfyart-1096-one-job-dry}
extra=${BEFORE_AFTER_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
[[ ! -e "$out" && "$out/" != "$repo/"* && -z $(git -C "$repo" status --porcelain) ]]
case "$mode" in
  simulate) receipt=$(realpath -e "${BEFORE_AFTER_RELEASE_QUOTE:-$anchor/dry-fenced-02/evidence.json}");;
  live)
    [[ ${BEFORE_AFTER_LIVE_APPROVED:-no} == yes && $(basename "$out") == live-before-01 ]]
    case "$out/" in /tmp/*|/dev/shm/*) exit 2 ;; esac
    receipt=$(realpath -e "${BEFORE_AFTER_RELEASE_QUOTE:?Verified authenticated native Cancel receipt}")
    [[ -n ${BEFORE_AFTER_RELEASE_QUOTE_SHA256:-} && -n ${BEFORE_AFTER_RELEASE_REHEARSAL:-} ]]
    ;;
  *) exit 2;;
esac
receipt_hash=$(sha256sum "$receipt"); receipt_hash=${receipt_hash%% *}
[[ "$receipt_hash" == "${BEFORE_AFTER_RELEASE_QUOTE_SHA256:-$receipt_hash}" ]]
scenario_hash=$(sha256sum "$scenario"); scenario_hash=${scenario_hash%% *}
case "$mode" in
  simulate)
    max=${BEFORE_AFTER_MAX_USD:-$("$python" -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["quote_total_usd"])' "$receipt")}
    marker="$out/simulated-one-before-attempt.json"
    ;;
  live)
    max=${BEFORE_AFTER_MAX_USD:?Explicit authorized limit for the one image}
    marker="$here/paid-before-attempt.$scenario_hash"
    exec 9>"$marker.lock"
    flock -n 9
    [[ ! -e "$marker" ]]
    ;;
esac
temp=$(mktemp -d /tmp/ca1092r.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir -m 700 "$out" "$temp/home"
network_env=()
if [[ "$mode" == simulate ]]; then
  cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$temp/loopback.so" -ldl
  network_env+=(GATE=1 LD_PRELOAD="$temp/loopback.so")
  if [[ -n ${BEFORE_AFTER_CATALOG_OVERLAY:-} ]]; then
    overlay=$(realpath -e "$BEFORE_AFTER_CATALOG_OVERLAY")
    network_env+=(BEFORE_AFTER_CATALOG_OVERLAY="$overlay")
  fi
else
  auth=$(realpath -e "${BEFORE_AFTER_AUTH_FILE:?Protected WaveSpeed authorization file path}")
  rehearsal=$(realpath -e "$BEFORE_AFTER_RELEASE_REHEARSAL")
  network_env+=(BEFORE_AFTER_LIVE_APPROVED=yes SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" BEFORE_AFTER_RELEASE_REHEARSAL="$rehearsal")
fi
cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" "${network_env[@]}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
  BEFORE_AFTER_ARTIFACTS="$out" BEFORE_AFTER_SOURCE="$source" BEFORE_AFTER_SCENARIO="$scenario" BEFORE_AFTER_ACTION=start \
  BEFORE_AFTER_RELEASE_MODE="$mode" BEFORE_AFTER_RELEASE_QUOTE="$receipt" BEFORE_AFTER_RELEASE_QUOTE_SHA256="$receipt_hash" \
  BEFORE_AFTER_RELEASE_MARKER="$marker" BEFORE_AFTER_MAX_USD="$max" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here/fixture:$native:$transport:$quote_guard:$release_helper:$job_guard:$extra" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$temp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no \
  "$here/fixture/test_before_after_upload.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git -C "$repo" status --porcelain) ]]
