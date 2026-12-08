#!/usr/bin/env bash
set -euo pipefail
umask 077
native=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$native")
repo=$(pwd)
mode=${1:?stock-dry, guarded-dry, official, simulate-start or live-start}
output=$(realpath -m "${2:?Fresh output directory}")
shared=$(realpath -e "${NAIVE_SHARED_QUOTE_FIXTURE:?Existing shared quote harness}")
[[ ! -e "$output" && $(git rev-parse HEAD) == 9db927553255a86a232e4efd698da977db7cac9e ]]
git diff --quiet && git diff --cached --quiet
supplier_fixture_mode=cancel-board
case "$mode" in
    stock-dry|guarded-dry)
        network=(GATE=1 LD_PRELOAD="$root/loopback.so")
        ;;
    official)
        auth=$(realpath -e "${NAIVE_AUTH_FILE:?Protected auth file path}")
        proof=$(realpath -e "${NAIVE_DRY_GUARDED:?Verified guarded-dry evidence JSON}")
        marker="$root/native/one-official-naive-quote.9db92755.json"
        [[ "$output" == "$root/native/official-cancel-01" && ! -e "$marker" ]]
        network=(YTBANNER_AUTH_FILE="$auth" NAIVE_DRY_GUARDED="$proof" NAIVE_OFFICIAL_MARKER="$marker"
                 HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
        ;;
    simulate-start|live-start)
        cancelled=$(realpath -e "${NAIVE_OFFICIAL_CANCEL:?Verified exact native official Cancel JSON}")
        network=(NAIVE_OFFICIAL_CANCEL="$cancelled")
        supplier_fixture_mode=single-native-start
        if [[ "$mode" == live-start ]]; then
            auth=$(realpath -e "${NAIVE_AUTH_FILE:?Protected auth file path}")
            simulation=$(realpath -e "${NAIVE_DRY_SINGLE:?Verified simulation evidence JSON}")
            marker="$root/native/naive-single-start-9db92755.json"
            [[ "$output" == "$root/native/live-start-01" && ! -e "$marker" && ! -e "${marker%.json}.accepted.json" ]]
            [[ "${NAIVE_EXCLUSIVE_WALLET_LANE:-}" == acknowledged ]]
            python - "$simulation" <<'PY'
import json,sys
from pathlib import Path
from xml.etree.ElementTree import parse

p=Path(sys.argv[1]); r=json.loads(p.read_bytes())
[suite]=parse(p.with_name("browser.xml")).getroot().findall("testsuite")
assert suite.get("tests")=="1" and all(suite.get(k)=="0" for k in ("failures","errors","skipped"))
assert r["verified"] and r["mode"]=="simulate-start" and not r["paid"] and r["original_canvas_bytes_equal"]
assert r["supplier_submits"]==r["native_starts"]==1 and r["supplier_uploads"]==0 and r["task"]=="task1"
assert r["pins"]["head"]=="9db927553255a86a232e4efd698da977db7cac9e"
assert r["price_request"] == {"model_id":"midjourney/text-to-image","input":{"aspect_ratio":"1:1"}}
PY
            network+=(YTBANNER_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}"
                       NAIVE_EXPECTED_OPENING_USD="${NAIVE_EXPECTED_OPENING_USD:?Expected reconciliation opening}")
        else
            marker="$output/one-simulated-start.json"
            network+=(GATE=1 LD_PRELOAD="$root/loopback.so")
        fi
        network+=(NAIVE_START_MARKER="$marker")
        ;;
    *) exit 2 ;;
esac
mkdir -p "$output/home"
env -i HOME="$output/home" TMPDIR=/tmp PATH="$PATH" "${network[@]}" \
    NAIVE_NATIVE_MODE="$mode" NAIVE_NATIVE_OUT="$output" YTBANNER_MODE="$supplier_fixture_mode" YTBANNER_OUT="$output" \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$repo/tests:$repo:$repo/..:$native:$shared${NAIVE_TEST_PYTHONPATH:+:$NAIVE_TEST_PYTHONPATH}" \
    "${NAIVE_PYTEST:-pytest}" -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short --show-capture=no \
    "$native/test_native_naive_quote.py" --basetemp "$output/pytest" --junitxml "$output/browser.xml" 2>&1 | tee "$output/browser.log"
