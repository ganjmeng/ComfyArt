#!/usr/bin/env bash
set -euo pipefail
umask 077
qa=$(cd "$(dirname "$0")" && pwd)
checkout=/workspace/scratch/comfyart-41-current-replay/ComfyArt
base=/workspace/scratch/comfyart-41-current-replay
shelf=/workspace/scratch/comfyart-41-reference-panel/fixture
shared=/workspace/scratch/comfyart-911-frozen-evidence/qa/product-packaging-native-befc01b/fixture
crayon=/workspace/scratch/comfyart-911-frozen-evidence/qa/pr1132-f612bcb6
extra=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
out=$(realpath -m "${1:?Fresh output directory}")
cd "$checkout"
[[ ! -e "$out" && -z $(git status --porcelain) ]]
[[ $(df -Pk "$checkout" | awk 'END {print $4}') -gt 74000 ]]
mkdir -m 700 "$out"
tmp=$(mktemp -d /tmp/comfyart-14.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" LD_PRELOAD="$tmp/loopback.so" GATE=1 \
  PACKAGING_QA_OUT="$out" CRAYON_ARCHIVE="$crayon" REFERENCE_PANEL_PIN="$qa/PIN.json" \
  STYLE_ARCHIVE=/workspace/scratch/comfyart-911-round4-assets STYLE_CASE=/workspace/scratch/comfyart-14-freeze/CASE.json \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$shared:$shelf:$base:$extra" \
  /workspace/.comfyart-test/bin/python -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$qa/style_replay.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
