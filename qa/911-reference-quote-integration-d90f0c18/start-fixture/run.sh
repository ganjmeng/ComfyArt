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
[[ $(git rev-parse HEAD) == d90f0c18a08a6420b9e55803b7e687b6de010cdd ]]
[[ $(git rev-parse 'HEAD^{tree}') == 570c57c8a4ac987e3ea2d2ac6ae23fb9370691db ]]
[[ $(git rev-parse HEAD:dist) == 3755252c5df66632de63912d8812934a81371801 ]]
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
