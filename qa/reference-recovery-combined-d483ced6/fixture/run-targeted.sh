#!/usr/bin/env bash
set -euo pipefail
umask 077
checkout=$(realpath -e "${1:?Provide the combined ComfyArt checkout}")
shared=$(realpath -e "${2:?Provide the shared fixture directory containing loopback.c}")
out=$(realpath -m "${3:?Provide a fresh test output directory}")
python_bin=$(command -v "${REPLAY_PYTHON:-python3}")
cd "$checkout"
[[ $(git rev-parse HEAD) == d483ced6824cdd2ffb8c4bbe37e6b4e963fe68af ]]
[[ $(git rev-parse HEAD:dist) == c1896d7d6819d2e6b4058d8f40a98142ce508bd3 ]]
[[ ! -e "$out" && -z $(git status --porcelain) ]]
case "$out/" in "$checkout/"*) exit 2;; esac
mkdir -m 700 "$out"
run_dir=$(mktemp -d /tmp/comfyart-reference-recovery-unit.XXXXXX)
trap 'rm -r -- "$run_dir"' EXIT
cc -Wall -Wextra -shared -fPIC -o "$run_dir/loopback.so" "$shared/loopback.c" -ldl
env -i PATH="$PATH" TMPDIR="$run_dir" GATE=1 LD_PRELOAD="$run_dir/loopback.so" GIT_NO_LAZY_FETCH=1 \
    PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONPATH="$checkout:$checkout/.." \
    "$python_bin" -m pytest -q -p no:cacheprovider --color=no --tb=short --basetemp="$run_dir/pytest" \
    --junitxml="$out/targeted.xml" tests/test_recovered_delivery_1194.py tests/test_recovered_plan_1194.py \
    tests/test_loose_upload_ref_952.py tests/test_bot_send.py tests/test_product_packaging_flow.py \
    tests/test_plan_quote_zero_904.py tests/test_paid_gen_guard.py 2>&1 | tee "$out/targeted.log"
[[ -z $(git status --porcelain) ]]
