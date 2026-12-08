#!/usr/bin/env bash
set -euo pipefail
umask 077

fixtures=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Clean ComfyArt candidate checkout}")
out=$(realpath -m "${2:?New evidence directory}")
python=${COMFYART_QA_PYTHON:-/workspace/.comfyart-test/bin/python}
chromium=${COMFYART_QA_CHROMIUM:-/usr/bin/chromium}
extra=${COMFYART_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
export GIT_NO_LAZY_FETCH=1
cd "$repo"
[[ ! -e "$out" && "$out/" != "$repo/"* ]]
[[ $(git rev-parse HEAD) == 6d5565ef23345760618d65f889c018bc22cfd943 ]]
[[ $(git rev-parse 'HEAD^{tree}') == 8521cfa91483556c49bc57a5387479e7e59aa534 ]]
[[ $(git rev-parse HEAD:dist) == 74d0b8fd4e5b19d719248280999ebab5097191b7 ]]
[[ -z $(git status --porcelain) ]]
mkdir "$out"
tmp=$(mktemp -d /tmp/ca-native-explicit-start.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir "$tmp/home"
cc -shared -fPIC "$fixtures/loopback.c" -o "$tmp/loopback.so" -ldl
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 \
  GATE=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
  LD_PRELOAD="$tmp/loopback.so" POSTER_CHROMIUM="$chromium" EXPLICIT_QUOTE_OUT="$out" \
  PYTHONPATH="$fixtures:$repo:$repo/..:$repo/tests:$extra" \
  "$python" -B "$fixtures/playwright-replay.py" -p conftest -c "$repo/pyproject.toml" \
  -q -p no:cacheprovider --tb=short --color=no --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" \
  "$fixtures/test_native_explicit_quote_start.py" 2>&1 | tee "$out/browser.log"
