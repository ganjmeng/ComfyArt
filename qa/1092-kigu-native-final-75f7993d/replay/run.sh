#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$(dirname "$here")")
repo=${CA_COMPARE_CHECKOUT:-"$scratch/comfyart-1092-native-final/ComfyArt"}
harness=${CA_COMPARE_HARNESS:-"$scratch/comfyart-1092-upload-replay"}
before=${CA_COMPARE_BEFORE:-"$scratch/comfyart-1092-kigu-before-mild-wear/live-before-01/supplier-original.jpg"}
after=${CA_COMPARE_AFTER:-"$scratch/comfyart-1092-kigu-after-clean-scene/live-after-01/supplier-original.jpg"}
python=${CA_COMPARE_PYTHON:-"/workspace/.comfyart-test/bin/python"}
out=$(realpath -m "${1:?Fresh result directory}")
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /tmp/ca1092-layout.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$harness/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
  CA_COMPARE_OUT="$out" CA_COMPARE_BEFORE="$before" CA_COMPARE_AFTER="$after" \
  CA_COMPARE_EXPECT_END="${CA_COMPARE_EXPECT_END:-done}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$harness:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$harness/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_frozen_final_agent.py" \
  2>&1 | tee "$out/browser.log"
