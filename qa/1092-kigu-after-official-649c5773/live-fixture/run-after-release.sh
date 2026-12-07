#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
repo="$here/ComfyArt"
native=/workspace/scratch/comfyart-1092-replay/publish-cc6
fence=/workspace/scratch/comfyart-1096-one-job-dry
price_fence=/workspace/scratch/comfyart-1109-sona-official-quote
python=/workspace/.comfyart-test/bin/python
mode=${1:?simulate or live}
out=$(realpath -m "${2:?Fresh durable evidence directory}")
delayed="$here/delayed-03/evidence.json"
cancel_dry="$here/cancel-fenced-03/evidence.json"
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
pins=$(GIT_NO_LAZY_FETCH=1 "$python" -B "$here/verify_quote_ready.py" "$repo" "$here/scenario.json" "$delayed" "$cancel_dry")
read -r head scenario_sha <<< "$pins"
temp=$(mktemp -d /dev/shm/comfyart-kigu-after-release.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
case "$mode" in
  simulate)
    marker="$out/simulated-single-attempt.json"
    source_quote="$cancel_dry"
    limit=0.04
    chosen=simulate-release
    capture=all
    cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$temp/loopback.so" -ldl
    env_mode=(GATE=1 LD_PRELOAD="$temp/loopback.so")
    ;;
  live)
    test "${KIGU_LIVE_APPROVED:-no}" = yes
    limit=${KIGU_MAX_USD:?Explicit ceiling for exactly one image}
    case "$out/" in /tmp/*|/dev/shm/*) exit 2 ;; esac
    marker="$here/paid-after-only-attempt.$head.$scenario_sha"
    exec 9>"$marker.lock"
    flock -n 9
    test ! -e "$marker"
    source_quote="$here/official-01/evidence.json"
    auth=$(realpath -e "${KIGU_AUTH_FILE:?Protected WaveSpeed auth file path}")
    test -f "$here/simulate-release-02/evidence.json"
    "$python" -B - "$here/simulate-release-02/evidence.json" "$scenario_sha" <<'GATE'
import json,sys
e=json.load(open(sys.argv[1]))
assert e["verified"] and e["mode"] == "simulate-release" and e["scenario_sha256"] == sys.argv[2]
assert e["supplier_price_requests"] == 2 and e["supplier_submits"] == e["native_starts"] == 1
assert e["supplier_uploads"] == e["stage_two_quotes"] == e["actual_external_cost_usd"] == 0
GATE
    chosen=live-once
    capture=no
    env_mode=(KIGU_LIVE_APPROVED=yes SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    ;;
  *) exit 2 ;;
esac
mkdir -m 700 "$out" "$temp/home"

cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" "${env_mode[@]}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_CHROMIUM=/usr/bin/chromium KIGU_AFTER_MODE="$chosen" KIGU_AFTER_OUT="$out" \
  KIGU_RELEASE_QUOTE="$source_quote" KIGU_RELEASE_MARKER="$marker" KIGU_MAX_USD="$limit" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$native:$fence:$price_fence:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$temp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture="$capture" "$here/test_after_once.py" \
  2>&1 | tee "$out/browser.log"
