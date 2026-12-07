#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
variant=/workspace/scratch/comfyart-1092-kigu-after-exact-option
base=/workspace/scratch/comfyart-1092-kigu-after-one-shot
repo="$base/ComfyArt"
native=/workspace/scratch/comfyart-1092-replay/publish-cc6
fence=/workspace/scratch/comfyart-1096-one-job-dry
price_fence=/workspace/scratch/comfyart-1109-sona-official-quote
python=/workspace/.comfyart-test/bin/python
out=$(realpath -m "${1:?Fresh result directory}")
case "$out/" in "$base/"*|"$variant/"*) exit 2 ;; esac
test ! -e "$out"
GIT_NO_LAZY_FETCH=1 "$python" -B "$variant/verify-once.py" "$repo"
verified_fee=$("$python" -B "$variant/release-fixture/seedream_receipt.py" "$variant/scenario.json" "$variant/official-01/evidence.json")
tmp=$(mktemp -d /dev/shm/comfyart-kigu-seedream-jpeg.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_CHROMIUM=/usr/bin/chromium KIGU_AFTER_MODE=simulate-release KIGU_AFTER_OUT="$out" \
  KIGU_RELEASE_QUOTE="$variant/official-01/evidence.json" KIGU_RELEASE_MARKER="$out/simulated-single-attempt.json" \
  KIGU_MAX_USD="$verified_fee" KIGU_PAID_JPEG_ARCHIVE="$variant/live-exact-01" KIGU_EXACT_RELEASE_FIXTURE="$variant/release-fixture" \
  PYTHONPATH="$repo/tests:$repo:$here:$variant/release-fixture:$variant:$native:$repo/..:$fence:$price_fence:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_seedream_jpeg.py" 2>&1 | tee "$out/browser.log"
