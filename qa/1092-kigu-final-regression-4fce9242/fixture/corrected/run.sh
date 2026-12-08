#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$(dirname "$here")")
repo=${KIGU_FINAL_CHECKOUT:-$scratch/comfyart-seedream-hidden-size/draft/ComfyArt}
native=${KIGU_FINAL_HARNESS:-$scratch/comfyart-1092-upload-replay}
python=${KIGU_FINAL_PYTHON:-/workspace/.comfyart-test/bin/python}
after=${KIGU_FINAL_AFTER:-$scratch/comfyart-1092-kigu-after-clean-scene/live-after-01/supplier-original.jpg}
before=${KIGU_FINAL_BEFORE:-$scratch/comfyart-1092-kigu-before-mild-wear/live-before-01/supplier-original.jpg}
out=$(realpath -m "${1:?Fresh result directory}")
action=${2:?start or cancel}
case "$action" in start|cancel) ;; *) exit 2 ;; esac
variant=${3:-frozen}
case "$variant" in frozen|explicit-output) ;; *) exit 2 ;; esac
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
temp=$(mktemp -d /tmp/ca1092f.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir -m 700 "$out" "$temp/home"
cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$temp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" GATE=1 LD_PRELOAD="$temp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
  KIGU_FINAL_OUT="$out" KIGU_FINAL_ACTION="$action" KIGU_FINAL_VARIANT="$variant" KIGU_FINAL_AFTER="$after" KIGU_FINAL_BEFORE="$before" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$native:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$temp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_final_native.py" \
  2>&1 | tee "$out/browser.log"
