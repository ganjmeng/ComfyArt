#!/usr/bin/env bash
set -euo pipefail
mode=$1
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(pwd)
output=$(realpath -m "${STUDIO_QA_OUT:?Provide a fresh output directory for this exact case}")
archive=$(realpath "${STUDIO_QA_ARCHIVE_DIR:?Provide the archive PNG for this case}")
pins=$(realpath "${STUDIO_QA_PINS:?Provide an immutable HEAD/tree/dist JSON pin}")
alias_test=tests/test_local_portrait_partial_intake_replay.py
[[ ! -e "$alias_test" && ! -L "$alias_test" ]]
[[ ! -e "$output/browser.log" && ! -e "$output/evidence.json" ]]
git diff --quiet && git diff --cached --quiet
mkdir -p "$output/home"
ln -s "$fixture/replay.py" "$alias_test"
trap 'unlink "$alias_test"' EXIT
# Supply a loopback-only network namespace or a localhost-only preload such as the one used by the repo harness.
: "${STUDIO_QA_LOOPBACK_PRELOAD:?Provide the localhost-only preload library for this fixture}"
env -i HOME="$output/home" PATH="$PATH" GATE=1 STUDIO_QA_MODE="$mode" STUDIO_QA_OUT="$output" STUDIO_QA_ARCHIVE_DIR="$archive" STUDIO_QA_PINS="$pins" \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$checkout:$checkout/..:$fixture${STUDIO_QA_TEST_PYTHONPATH:+:$STUDIO_QA_TEST_PYTHONPATH}" LD_PRELOAD="$STUDIO_QA_LOOPBACK_PRELOAD" \
    "${STUDIO_QA_PYTEST:-pytest}" -q --tb=short "$alias_test" --basetemp "$output/pytest" --junitxml "$output/browser.xml" 2>&1 | tee "$output/browser.log"
