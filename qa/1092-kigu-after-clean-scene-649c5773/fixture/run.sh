#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=/workspace/scratch/comfyart-1092-kigu-after-one-shot/ComfyArt
native=/workspace/scratch/comfyart-1092-replay/publish-cc6
fence=/workspace/scratch/comfyart-1096-one-job-dry
base=/workspace/scratch/comfyart-1092-kigu-after-one-shot
price_fence=/workspace/scratch/comfyart-1109-sona-official-quote
python=/workspace/.comfyart-test/bin/python
mode=${1:?start or cancel-fenced}
out=$(realpath -m "${2:?New evidence directory}")
case "$mode" in start|cancel-fenced) ;; *) exit 2 ;; esac
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
test -z "$(GIT_NO_LAZY_FETCH=1 git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /dev/shm/comfyart-kigu-after.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_CHROMIUM=/usr/bin/chromium KIGU_AFTER_MODE="$mode" KIGU_AFTER_OUT="$out" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$native:$base:$fence:$price_fence:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_after_once.py" 2>&1 | tee "$out/browser.log"
