#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
checkout=$(realpath -e -- "${COMFYART:?Provide the clean pinned checkout}")
archive=$(realpath -e -- "${REVIEW_ASSETS:?Provide the review assets root}")
source=$(realpath -e -- "${PORTRAIT_SOURCE:?Provide the published frozen portrait PNG}")
pin=$(realpath -e -- "${REPLAY_PIN:?Provide the exact product pin JSON}")
out=$(realpath -m -- "${1:?Provide a fresh evidence directory}")
python_bin=$(command -v "${COMFYART_QA_PYTHON:-python3}")
extra=${COMFYART_QA_PYTHONPATH:-}
shared="$archive/qa/product-packaging-native-befc01b/fixture"
model="$archive/qa/1198-approved-reference-edit/fixture"
[[ ! -e "$out" && "$out/" != "$checkout/"* && "$out/" != "$archive/"* ]]
cd -- "$archive"
sha256sum --check "$here/ARCHIVE_SHA256SUMS"
cd -- "$checkout"
export GIT_NO_LAZY_FETCH=1
[[ -z $(git status --porcelain) ]]
mkdir -m 700 -- "$out"
tmp=$(mktemp -d "${COMFYART_QA_TMP_ROOT:-/tmp}/comfyart-dimension-replay.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 -- "$tmp/home" "$tmp/packages"
ln -s -- "$checkout" "$tmp/packages/ComfyArt"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl

env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  PACKAGING_QA_OUT="$out" PORTRAIT_SOURCE="$source" REPLAY_CASE="$model/CASE.json" REPLAY_MODE=stock REPLAY_PIN="$pin" \
  PORTRAIT_ARCHIVE="$archive/qa/1108-paid-full-capture-5eb2cd61" \
  PYTHONPATH="$tmp/packages:$checkout:$checkout/tests:$shared:$model${extra:+:$extra}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/dimension_replay.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
