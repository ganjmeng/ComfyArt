#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath "${1:?clean main checkout}")
assets=$(realpath "${2:?public asset root}")
out=$(realpath -m "${3:?new results directory}")
python=$(command -v "${PYTHON:-python3}")
cd "$repo"
[[ ! -e $out && -z $(git status --porcelain) ]]
mkdir -p "$out/home"
cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$here/loopback.c" -ldl
module=tests/test_local_archive_reopen.py
ln -s "$here/reopen.py" "$module"
trap 'unlink "$module"' EXIT
env -i HOME="$out/home" PATH="$PATH" LD_PRELOAD="$out/loopback.so" \
  INPUT_ROOT="$assets" QA_OUT="$out" CASE_DIR="$here/.." \
  PYTHONPATH="$repo:$(dirname "$repo"):${EXTRA_PATH:-}" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  "$python" -m pytest -q -p no:cacheprovider --tb=short --basetemp="$out/pytest" "$module" 2>&1 | tee "$out/browser.log"
