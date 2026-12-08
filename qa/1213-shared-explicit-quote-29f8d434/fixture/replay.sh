#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# == 2 ]] || { printf '%s\n' 'Usage: replay.sh EXACT_COMFYART_CHECKOUT NEW_EVIDENCE_DIR' >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "$1")
out=$(realpath -m "$2")
python=${POSTER_PYTHON:-$(command -v python3)}
chromium=${POSTER_CHROMIUM:-$(command -v chromium || command -v chromium-browser)}
extra=${POSTER_EXTRA_PYTHONPATH:-}
[[ -x "$python" && -x "$chromium" && -f "$repo/dist/index.html" && ! -e "$out" ]]
case "$out/" in "$repo/"*) exit 2 ;; esac
export GIT_NO_LAZY_FETCH=1
cd "$repo"
[[ $(git rev-parse HEAD) == 29f8d4340bae224355ae14cdd70702c52ab0653c ]]
[[ $(git rev-parse 'HEAD^{tree}') == db12200ba5ee12ceb522f3c71ac93fdc6abdcb56 ]]
[[ $(git rev-parse HEAD:dist) == 74d0b8fd4e5b19d719248280999ebab5097191b7 ]]
git diff --quiet --no-ext-diff
git diff --cached --quiet --no-ext-diff
mkdir -p "$out"
stage=$(mktemp -d /tmp/ca1213-native.XXXXXX)
trap 'rm -r -- "$stage"' EXIT
mkdir "$stage/home"
cc -shared -fPIC "$here/loopback.c" -o "$stage/loopback.so" -ldl
env -i PATH="$PATH" HOME="$stage/home" TMPDIR="$stage" GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
  LD_PRELOAD="$stage/loopback.so" EXPLICIT_QUOTE_OUT="$out" POSTER_CHROMIUM="$chromium" \
  COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$repo/tests:$repo:$repo/..:$here${extra:+:$extra}" \
  "$python" -B "$here/playwright-replay.py" -p conftest -p no:cacheprovider -c "$repo/pyproject.toml" \
  -q --tb=short --basetemp="$stage/pytest" --junitxml="$out/browser.xml" "$here/test_native_explicit_quote.py" \
  2>&1 | tee "$out/browser.log"
