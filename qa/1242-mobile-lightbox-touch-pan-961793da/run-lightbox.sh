#!/usr/bin/env bash
set -euo pipefail
if [ "$#" -lt 2 ]; then
    echo "Usage: run-lightbox.sh CHECKOUT OUTPUT_DIR [REVIEW_PNG]" >&2
    exit 2
fi
checkout=$(realpath -e "$1")
out=$(realpath -m "$2")
proof=
if [ "$#" -ge 3 ]; then
    proof=$(realpath -e "$3")
fi
mkdir -p "$out"
cd "$checkout"
env PYTHONDONTWRITEBYTECODE=1 LIGHTBOX_REVIEW_PNG="$proof" SHOT_OUT="$out" \
    "${COMFYART_TEST_PYTHON:-python3}" -m pytest -q --tb=short --junitxml="$out/results.xml" \
    -k '((skill and e2e) or 650 or creator or (e2e and 712)) and not gate_skip' \
    tests/test_e2e_lightbox_pan_911.py | tee "$out/test.log"
