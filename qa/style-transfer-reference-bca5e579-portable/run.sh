#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd -- "$(dirname -- "$0")" && pwd -P)
archive=$(realpath -e -- "${REVIEW_ASSETS:-$here/../..}")
checkout=$(realpath -e -- "${COMFYART:-$PWD}")
out=$(realpath -m -- "${1:?Usage: run.sh FRESH_OUTPUT_DIRECTORY}")
python_bin=$(command -v "${COMFYART_QA_PYTHON:-python3}")
extra=${COMFYART_QA_PYTHONPATH:-}
style="$archive/qa/style-transfer-reference-bca5e579"
references="$archive/qa/project-reference-preparation-bca5e579/fixture"
baseline="$archive/qa/1132-current-main-9db92755/fixture"
shared="$archive/qa/product-packaging-native-befc01b/fixture"

if [[ -e "$out" || "$out/" == "$checkout/"* || "$out/" == "$archive/"* ]]; then
  printf '%s\n' 'Choose a fresh output directory outside both source trees.' >&2
  exit 2
fi
export GIT_NO_LAZY_FETCH=1
cd -- "$archive"
sha256sum --check "$here/ARCHIVE_SHA256SUMS"
cd -- "$checkout"
actual=$(git rev-parse HEAD HEAD^{tree} HEAD:dist)
expected=$'bca5e57918c28fb711b1069fa1884f64fb7d0d5a\nbe27816056443368daf7408a6a9d76ea1bc92762\nb6054dd78485c72025f73d800a164dc00e3fa741'
if [[ "$actual" != "$expected" || -n $(git status --porcelain) ]]; then
  printf '%s\n' 'A clean checkout of the pinned ComfyArt commit, tree and dist is required.' >&2
  exit 2
fi
[[ -x /usr/bin/chromium ]] || { printf '%s\n' 'The archived test requires Chromium at /usr/bin/chromium.' >&2; exit 2; }
mkdir -m 700 -- "$out"
tmp=$(mktemp -d "${COMFYART_QA_TMP_ROOT:-/tmp}/comfyart-style-replay.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 -- "$tmp/home" "$tmp/packages"
ln -s -- "$checkout" "$tmp/packages/ComfyArt"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl

env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  PACKAGING_QA_OUT="$out" CRAYON_ARCHIVE="$archive/qa/pr1132-f612bcb6" \
  REFERENCE_PANEL_PIN="$style/PIN.json" STYLE_ARCHIVE="$archive" STYLE_CASE="$style/CASE.json" \
  PYTHONPATH="$tmp/packages:$checkout:$checkout/tests:$shared:$references:$baseline${extra:+:$extra}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$style/style_replay.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
