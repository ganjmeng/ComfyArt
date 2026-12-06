#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
out=$(realpath -m "${1:?Use a fresh output directory}")
cd "$here/ComfyArt"
[[ ! -e "$out" && -z "$(git status --porcelain)" && "$(git rev-parse HEAD)" == 7c8742d50831c3a5e8e276fdf314fe6c2ad1cf65 ]]
mkdir -p "$out/home"
cc -shared -fPIC -o "$out/loopback.so" "$here/fixture/loopback.c" -ldl
alias=tests/test_local_aura_archive_42.py
[[ ! -e "$alias" && ! -L "$alias" ]]
ln -s "$here/fixture/replay.py" "$alias"
trap 'unlink "$alias"' EXIT
extra=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
env -i HOME="$out/home" PATH="$PATH" GATE=1 LD_PRELOAD="$out/loopback.so" AURA_REPLAY_OUT="$out" \
    PYTHONPATH="$PWD:$PWD/..:$here/fixture:$extra" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    /workspace/.comfyart-test/bin/python -m pytest -q -p no:cacheprovider --tb=short \
    --basetemp="$out/pytest" --junitxml="$out/browser.xml" "$alias" 2>&1 | tee "$out/browser.log"
