#!/usr/bin/env bash
set -euo pipefail
here="$(cd -- "$(dirname -- "$0")" && pwd)"
python="${PREREQ_PYTHON:-/workspace/.comfyart-test/bin/python}"
scratch="$(mktemp -d /tmp/creator-choice-prereq.XXXXXXXX)"
trap 'rm -rf -- "$scratch"' EXIT

run() (
    cd -- "$1"
    test "$(git rev-parse HEAD)" = "$2"
    git diff --quiet && git diff --cached --quiet
    env -i PATH="$PATH" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
        PYTHONPATH="$PWD/tests:$PWD/.." "$python" -m pytest -q -s -p conftest \
        -o asyncio_mode=auto -o "cache_dir=$scratch/$3-cache" --basetemp="$scratch/$3-test" \
        "$here/test_receipt_prerequisites.py" -k "$3"
)
run "${1:?Pass the exact 78aaa65 checkout.}" 78aaa65fe58c47f4094409b9fd74682a6b6d1274 exact_78a
run "${2:?Pass the exact 218d965 checkout.}" 218d965033bba321ce753c3409d9cbe2d51454ed exact_218d965
