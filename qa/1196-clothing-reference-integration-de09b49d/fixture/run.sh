#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(dirname "$here")
checkout="$root/ComfyArt"
out=$(realpath -m "${1:?Provide a fresh output directory}")
archive=$(realpath -e "${CLOTHING_REVIEW_ASSETS:?Provide the review archive}")
shared="$archive/qa/product-packaging-native-befc01b/fixture"
reference=$(realpath -e "${CLOTHING_REFERENCES:?Provide the frozen #39 inputs directory}")
historical=$(realpath -e "${CLOTHING_HISTORICAL:?Provide the archived #39 output directory}")
python_bin=$(command -v "${CLOTHING_QA_PYTHON:-python3}")
extra=${CLOTHING_TEST_PYTHONPATH:-}
cd "$checkout"
[[ ! -e "$out" && -z $(git status --porcelain) && "$out/" != "$checkout/"* ]]
mkdir -m700 "$out"
tmp=$(mktemp -d "$root/browser-runtime.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir -m700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl
env -i HOME="$tmp/home" TMPDIR="$tmp" PATH="$PATH" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  PACKAGING_QA_OUT="$out" CLOTHING_REFERENCES="$reference" CLOTHING_HISTORICAL="$historical" \
  PYTHONPATH="$checkout:$root:$checkout/tests:$shared${extra:+:$extra}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/replay.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
