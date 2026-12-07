#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
variant=$(dirname "$here")
base=/workspace/scratch/comfyart-1092-kigu-after-one-shot
repo="$base/ComfyArt"
native=/workspace/scratch/comfyart-1092-replay/publish-cc6
fence=/workspace/scratch/comfyart-1096-one-job-dry
price_fence=/workspace/scratch/comfyart-1109-sona-official-quote
python=/workspace/.comfyart-test/bin/python
mode=${1:?simulate or live}
out=$(realpath -m "${2:?Fresh durable evidence directory}")
source_quote="$variant/official-01/evidence.json"
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
pins=$(GIT_NO_LAZY_FETCH=1 "$python" -B "$variant/verify-once.py" "$repo")
GIT_NO_LAZY_FETCH=1 "$python" -B "$base/verify_quote_ready.py" "$repo" "$base/scenario.json"   "$base/delayed-03/evidence.json" "$base/cancel-fenced-03/evidence.json" >/dev/null
verified_fee=$("$python" -B "$here/seedream_receipt.py" "$variant/scenario.json" "$source_quote")
read -r head scenario_sha <<< "$pins"
temp=$(mktemp -d /dev/shm/comfyart-kigu-after-release.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
case "$mode" in
  simulate)
    marker="$out/simulated-single-attempt.json"
    limit="$verified_fee"
    chosen=simulate-release
    capture=all
    cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$temp/loopback.so" -ldl
    env_mode=(GATE=1 LD_PRELOAD="$temp/loopback.so")
    ;;
  live)
    test "${KIGU_LIVE_APPROVED:-no}" = yes
    limit=${KIGU_MAX_USD:?Explicit ceiling for exactly one image}
    case "$out/" in /tmp/*|/dev/shm/*) exit 2 ;; esac
    marker="$variant/paid-after-only-attempt.$head.$scenario_sha"
    exec 9>"$marker.lock"
    flock -n 9
    test ! -e "$marker"
    auth=$(realpath -e "${KIGU_AUTH_FILE:?Protected WaveSpeed auth file path}")
    test -f "$here/simulate-jpeg-01/evidence.json"
    "$python" -B - "$here/simulate-jpeg-01/evidence.json" "$scenario_sha" "$source_quote" "$verified_fee" <<'GATE'
from hashlib import sha256
import json,sys
from pathlib import Path
from xml.etree.ElementTree import parse
path=Path(sys.argv[1])
e=json.loads(path.read_bytes())
[suite]=parse(path.with_name("browser.xml")).getroot().findall("testsuite")
assert suite.get("tests") == "1" and all(suite.get(key) == "0" for key in ("failures","errors","skipped"))
assert e["verified"] and e["mode"] == "simulate-release" and e["scenario_sha256"] == sys.argv[2]
assert e["official_quote_sha256"] == sha256(Path(sys.argv[3]).read_bytes()).hexdigest()
assert e["supplier_price_requests"] == 2 and e["supplier_submits"] == e["native_starts"] == 1
assert e["supplier_uploads"] == e["stage_two_quotes"] == e["actual_external_cost_usd"] == 0
assert e["billing_is_local_simulation"] and e["wallet_delta_usd"] == e["usage_usd"] == sys.argv[4]
assert e["physical_dimensions_match"] and e["duplicate_reservation_blocked"]
assert e["supplier_fixture"]["format"] == "JPEG" and e["supplier_fixture"]["sha256"] == e["canvas_sha256"]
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
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$variant:$native:$base:$fence:$price_fence:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$temp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture="$capture" "$here/test_after_once.py" \
  2>&1 | tee "$out/browser.log"
