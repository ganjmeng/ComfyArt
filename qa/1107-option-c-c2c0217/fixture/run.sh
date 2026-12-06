#!/usr/bin/env bash
set -euo pipefail
mode=$1
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(pwd)
output=$(realpath -m "${STUDIO_OUT:?Provide a fresh output directory for this exact case}")
reference=$(realpath "${STUDIO_REFERENCE_PNG:?Provide the reference PNG for this case}")
pins=$(realpath "${STUDIO_PINS:?Provide an immutable HEAD/tree/dist JSON pin}")
alias_test=tests/test_local_studio_model_replay.py
[[ ! -e "$alias_test" && ! -L "$alias_test" ]]
[[ ! -e "$output/browser.log" && ! -e "$output/evidence.json" ]]
git diff --quiet && git diff --cached --quiet
mkdir -p "$output/home"
ln -s "$fixture/replay.py" "$alias_test"
trap 'unlink "$alias_test"' EXIT
# Supply a loopback-only network namespace or a localhost-only preload such as the one used by the repo harness.
: "${STUDIO_LOOPBACK_PRELOAD:?Provide the localhost-only preload library for this fixture}"
env -i HOME="$output/home" PATH="$PATH" GATE=1 STUDIO_MODE="$mode" STUDIO_OUT="$output" STUDIO_REFERENCE_PNG="$reference" STUDIO_PINS="$pins" \
    STUDIO_HISTORICAL_PNG="${STUDIO_HISTORICAL_PNG:?Provide the option-C archival output}" STUDIO_HISTORICAL_PROMPT="${STUDIO_HISTORICAL_PROMPT:?Provide the exact archival prompt}" \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$checkout:$checkout/..:$fixture${STUDIO_TEST_PYTHONPATH:+:$STUDIO_TEST_PYTHONPATH}" LD_PRELOAD="$STUDIO_LOOPBACK_PRELOAD" \
    "${STUDIO_PYTEST:-pytest}" -q --tb=short "$alias_test" --basetemp "$output/pytest" --junitxml "$output/browser.xml" 2>&1 | tee "$output/browser.log"
