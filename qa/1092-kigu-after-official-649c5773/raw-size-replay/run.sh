#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
arch=/workspace/scratch/comfyart-1092-kigu-after-one-shot
repo="$arch/ComfyArt"
native=/workspace/scratch/comfyart-1092-replay/publish-cc6
fence=/workspace/scratch/comfyart-1096-one-job-dry
price_fence=/workspace/scratch/comfyart-1109-sona-official-quote
python=/workspace/.comfyart-test/bin/python
out=$(realpath -m "${1:?Fresh replay output directory}")
case "$out/" in "$arch/"*) exit 2 ;; esac
test ! -e "$out"
dry="$arch/cancel-fenced-03/evidence.json"
GIT_NO_LAZY_FETCH=1 "$python" -B "$arch/verify_quote_ready.py" "$repo" "$arch/scenario.json" "$arch/delayed-03/evidence.json" "$dry"
tmp=$(mktemp -d /dev/shm/comfyart-kigu-after-raw-negative.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_CHROMIUM=/usr/bin/chromium KIGU_AFTER_MODE=simulate-release KIGU_AFTER_OUT="$out" \
  KIGU_RELEASE_QUOTE="$dry" KIGU_RELEASE_MARKER="$out/simulated-single-attempt.json" KIGU_MAX_USD=0.04 \
  KIGU_PAID_AFTER_ARCHIVE="$arch/live-after-01" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$arch:$native:$fence:$price_fence:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_kigu_raw_size_negative.py" 2>&1 | tee "$out/browser.log"
