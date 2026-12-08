#!/usr/bin/env bash
set -euo pipefail
umask 077
directory=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$directory")
repo=$(pwd)
mode=${1:?guarded-dry, official, simulate-start or live-start}
out=$(realpath -m "${2:?Fresh evidence directory}")
shared=$(realpath -e "${NAIVE_SHARED_QUOTE_FIXTURE:?Shared native quote fixture path}")
[[ ! -e "$out" && $(git rev-parse HEAD) == 9db927553255a86a232e4efd698da977db7cac9e ]]
git diff --quiet && git diff --cached --quiet
supplier_fixture_mode=cancel-board
case "$mode" in
    guarded-dry) network=(GATE=1 LD_PRELOAD="$root/loopback.so") ;;
    official)
        [[ "$out" == "$directory/official-cancel-01" ]]
        marker="$directory/only-flare-official-price.9db92755.json"
        [[ ! -e "$marker" ]]
        dry=$(realpath -e "${FLARE_DRY_CANCEL:?Verified guarded quote proof JSON}")
        auth=$(realpath -e "${NAIVE_AUTH_FILE:?Protected WaveSpeed auth file path}")
        network=(YTBANNER_AUTH_FILE="$auth" NAIVE_DRY_GUARDED="$dry" NAIVE_OFFICIAL_MARKER="$marker"
                 HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
        ;;
    simulate-start|live-start)
        cancel=$(realpath -e "${FLARE_CANCEL_RECEIPT:?Verified official Flare cancel JSON}")
        supplier_fixture_mode=single-flare-local-only
        network=(FLARE_CANCEL_RECEIPT="$cancel")
        if [[ "$mode" == live-start ]]; then
            [[ "$out" == "$directory/live-start-01" && "${NAIVE_EXCLUSIVE_WALLET_LANE:-}" == acknowledged ]]
            marker="$directory/naive-single-flare-9db92755.json"
            [[ ! -e "$marker" && ! -e "${marker%.json}.accepted.json" ]]
            proof=$(realpath -e "${FLARE_DRY_START:?Completed exact local single Start proof}")
            auth=$(realpath -e "${NAIVE_AUTH_FILE:?Protected WaveSpeed auth file path}")
            python - "$proof" <<'PY'
from decimal import Decimal
import json,sys
from pathlib import Path
from xml.etree.ElementTree import parse
p=Path(sys.argv[1]); r=json.loads(p.read_bytes())
[suite]=parse(p.with_name("browser.xml")).getroot().findall("testsuite")
assert suite.get("tests")=="1" and all(suite.get(k)=="0" for k in ("failures","errors","skipped"))
assert r["verified"] and r["simulated"] and r["mode"]=="simulate-start" and not r["paid"]
assert r["price_request"]=={"model_id":"openai/gpt-image-2.6-flare/text-to-image","input":{"aspect_ratio":"1:1","resolution":"1k"}}
assert Decimal(r["named_model_price"])<=Decimal("0.045") and r["supplier_task"]=="task1"
assert r["supplier_submits"]==1 and r["supplier_uploads"]==0 and r["original_canvas_bytes_equal"]
PY
            network+=(YTBANNER_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}"
                       FLARE_EXPECTED_OPENING_USD="${FLARE_EXPECTED_OPENING_USD:?Reconciled opening balance}")
        else
            marker="$out/only-flare-simulated-start.json"
            network+=(GATE=1 LD_PRELOAD="$root/loopback.so")
            if [[ -n "${FLARE_REPLAY_PAID:-}" ]]; then
                archived=$(realpath -e "$FLARE_REPLAY_PAID")
                network+=(FLARE_REPLAY_PAID="$archived")
            fi
        fi
        network+=(FLARE_START_MARKER="$marker")
        ;;
    *) exit 2 ;;
esac
mkdir -p "$out/home"
env -i HOME="$out/home" TMPDIR=/tmp PATH="$PATH" "${network[@]}" \
    FLARE_MODE="$mode" FLARE_OUT="$out" YTBANNER_OUT="$out" YTBANNER_MODE="$supplier_fixture_mode" \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$repo/tests:$repo:$repo/..:$directory:$root/native:$shared${NAIVE_TEST_PYTHONPATH:+:$NAIVE_TEST_PYTHONPATH}" \
    "${NAIVE_PYTEST:-pytest}" -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short --show-capture=no \
    "$directory/test_flare_native.py" --basetemp "$out/pytest" --junitxml "$out/browser.xml" 2>&1 | tee "$out/browser.log"
