#!/usr/bin/env bash
set -euo pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd -P)"
scratch="$(dirname "$here")"
repo="$scratch/comfyart-1092-gate-browser-compat/exact/ComfyArt"
harness="$scratch/comfyart-1092-upload-replay"
source="${NATIVE_SCALE_SOURCE:-$scratch/comfyart-unranked-naive-illustration/publish/flare/paid/supplier-original.png}"
out="$(realpath -m "${1:?Fresh output path}")"
[[ $# == 1 && "$out" == "$here/"* && ! -e "$out" ]]
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /tmp/ca-naive-scale.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$harness/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
  NATIVE_SCALE_OUT="$out" NATIVE_SCALE_SOURCE="$source" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$harness:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  /workspace/.comfyart-test/bin/python "$harness/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/test_native_scale.py" \
  2>&1 | tee "$out/browser.log"
