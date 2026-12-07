#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Provide the clean pinned ComfyArt checkout}")
output=$(realpath -m "${2:?Provide a fresh results directory}")
runner=${AIMODEL_TEST_PYTHON:-python3}
extra=${AIMODEL_TEST_PYTHONPATH:-}
asset=$(realpath -e "${AIMODEL_FROZEN_PAID_PNG:-$fixture/../live/supplier-original.png}")
case "$output/" in "$checkout/"*) exit 2 ;; esac
test ! -e "$output"
cd "$checkout"
test -z "$(git status --porcelain)"
scratch=$(mktemp -d "${AIMODEL_REPLAY_TEMP:-/tmp}/comfyart-ai-model-replay.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home" "$output"
cc -Wall -Wextra -shared -fPIC "$fixture/loopback.c" -o "$scratch/loopback.so" -ldl
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" \
    GATE=1 LD_PRELOAD="$scratch/loopback.so" AIMODEL_OUT="$output" AIMODEL_MODE=dry \
    AIMODEL_PINS="$fixture/pins.json" AIMODEL_FROZEN_PAID_PNG="$asset" \
    PYTHONPATH="$checkout/tests:$checkout:$checkout/..:$fixture${extra:+:$extra}" \
    PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
    "$runner" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider \
    -q --tb=short --basetemp="$scratch/pytest" --junitxml="$output/browser.xml" "$fixture/replay_ai_model.py" \
    2>&1 | tee "$output/browser.log"
