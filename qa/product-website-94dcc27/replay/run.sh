#!/usr/bin/env bash
set -euo pipefail
mode=$1
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(pwd)
output=${SONA_OUT:-$(mktemp -d /tmp/comfyart-sona.XXXXXX)}
reference=$(realpath "${SONA_REFERENCE_PNG:?Provide the reference PNG for this case}")
alias_test=tests/test_local_sona_replay.py
[[ ! -e "$alias_test" && ! -L "$alias_test" ]]
git diff --quiet && git diff --cached --quiet
mkdir -p "$output/home"
ln -s "$fixture/replay.py" "$alias_test"
trap 'unlink "$alias_test"' EXIT
# Supply a loopback-only network namespace or a localhost-only preload such as the one used by the repo harness.
: "${SONA_LOOPBACK_PRELOAD:?Provide the localhost-only preload library for this fixture}"
env -i HOME="$output/home" PATH="$PATH" GATE=1 SONA_MODE="$mode" SONA_OUT="$output" SONA_REFERENCE_PNG="$reference" \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$checkout:$checkout/..:$fixture${SONA_TEST_PYTHONPATH:+:$SONA_TEST_PYTHONPATH}" LD_PRELOAD="$SONA_LOOPBACK_PRELOAD" \
    "${SONA_PYTEST:-pytest}" -q --tb=short "$alias_test" --basetemp "$output/pytest" --junitxml "$output/browser.xml" 2>&1 | tee "$output/browser.log"
