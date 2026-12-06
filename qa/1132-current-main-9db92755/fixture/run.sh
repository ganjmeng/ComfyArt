#!/usr/bin/env bash
set -euo pipefail
umask 077

fixture_dir=$(cd "$(dirname "$0")" && pwd)
archive_dir=$(cd "$fixture_dir/../../.." && pwd)
checkout=$(pwd)
out=$(realpath -m "${1:?Use a fresh output directory}")
python_bin=$(command -v "${COMFYART_REPLAY_PYTHON:-python}")
shared="$archive_dir/qa/product-packaging-native-befc01b/fixture"
case_assets="$archive_dir/qa/pr1132-f612bcb6"
entry=tests/test_local_crayon_frozen_41.py

[[ ! -e "$out" && ! -e "$entry" && ! -L "$entry" ]]
[[ "$(git rev-parse HEAD)" == 9db927553255a86a232e4efd698da977db7cac9e ]]
[[ -z "$(git status --porcelain)" ]]

mkdir -p "$out/home"
cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
ln -s "$fixture_dir/replay.py" "$entry"
trap 'unlink "$entry"' EXIT

env -i HOME="$out/home" PATH="$PATH" GATE=1 LD_PRELOAD="$out/loopback.so" \
    PACKAGING_QA_OUT="$out" CRAYON_ARCHIVE="$case_assets" \
    PYTHONPATH="$checkout:$checkout/..:$shared${COMFYART_REPLAY_PYTHONPATH:+:$COMFYART_REPLAY_PYTHONPATH}" \
    PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -q -p no:cacheprovider --tb=short \
    --basetemp="$out/pytest" --junitxml="$out/browser.xml" "$entry" 2>&1 | tee "$out/browser.log"
