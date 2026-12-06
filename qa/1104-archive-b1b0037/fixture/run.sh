#!/usr/bin/env bash
set -euo pipefail
mode=$1
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(pwd)
output=$(realpath -m "${AIMODEL_OUT:?Provide a fresh output directory for this exact case}")
pins=$(realpath "${AIMODEL_PINS:?Provide an immutable HEAD/tree/dist JSON pin}")
alias_test=tests/test_local_ai_model_replay.py
[[ ! -e "$alias_test" && ! -L "$alias_test" ]]
[[ ! -e "$output/browser.log" && ! -e "$output/evidence.json" ]]
git diff --quiet && git diff --cached --quiet
mkdir -p "$output/home"
ln -s "$fixture/replay.py" "$alias_test"
trap 'unlink "$alias_test"' EXIT
# Supply a loopback-only network namespace or a localhost-only preload such as the one used by the repo harness.
: "${AIMODEL_LOOPBACK_PRELOAD:?Provide the localhost-only preload library for this fixture}"
env -i HOME="$output/home" PATH="$PATH" GATE=1 AIMODEL_MODE="$mode" AIMODEL_OUT="$output" AIMODEL_PINS="$pins" \
    AIMODEL_HISTORICAL_PNG="${AIMODEL_HISTORICAL_PNG:?Provide the historical right PNG}" \
    AIMODEL_HISTORICAL_PROMPT="${AIMODEL_HISTORICAL_PROMPT:?Provide the historical right prompt}" \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$checkout:$checkout/..:$fixture${AIMODEL_TEST_PYTHONPATH:+:$AIMODEL_TEST_PYTHONPATH}" LD_PRELOAD="$AIMODEL_LOOPBACK_PRELOAD" \
    "${AIMODEL_PYTEST:-pytest}" -q --tb=short "$alias_test" --basetemp "$output/pytest" --junitxml "$output/browser.xml" 2>&1 | tee "$output/browser.log"
