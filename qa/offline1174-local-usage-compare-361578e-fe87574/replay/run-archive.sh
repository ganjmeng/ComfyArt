#!/usr/bin/env bash
set -euo pipefail
umask 077

root=$(cd "$(dirname "$0")" && pwd)
output=$(realpath -m "${POSTER_QA_OUT:?Set a fresh output directory}")
archive=$(realpath "${POSTER_ARCHIVE:?Set the local original staging directory}")
placed_still=${POSTER_PLACED_STILL:-}
if [[ -n "$placed_still" ]]; then
  placed_still=$(realpath "$placed_still")
fi
cd "${POSTER_CHECKOUT:-$root/ComfyArt}"
git diff --quiet && git diff --cached --quiet
alias_test=tests/test_1138_archived_lineage.py
test ! -e "$output" && test ! -e "$alias_test" && test ! -L "$alias_test"
mkdir -p "$output/home"
cc -shared -fPIC "$root/loopback.c" -o "$output/loopback.so" -ldl
temp_dir=$(mktemp -d /tmp/ca45.XXXXXX)
ln -s "$root/test_archived_package.py" "$alias_test"
trap 'unlink "$alias_test"; rm -rf -- "$temp_dir"' EXIT

qa_python=/workspace/.comfyart-test/bin/python
extra=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
env -i HOME="$output/home" TMPDIR="$temp_dir" PATH="$PATH" GATE=1 LD_PRELOAD="$output/loopback.so" \
  PYTHONPATH="$PWD:$PWD/..:$root:$extra" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_MODE=archive POSTER_SECONDS=6 POSTER_CASE_MAX_USD=2 POSTER_QA_OUT="$output" POSTER_ARCHIVE="$archive" \
  POSTER_PLACED_STILL="$placed_still" \
  "$qa_python" -m pytest -q --tb=short "$alias_test" -o "cache_dir=$output/cache" --basetemp="$output/pytest" \
  --junitxml="$output/browser.xml" 2>&1 | tee "$output/browser.log"
