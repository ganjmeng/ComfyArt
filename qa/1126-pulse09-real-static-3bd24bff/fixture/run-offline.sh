#!/usr/bin/env bash
set -euo pipefail
umask 077

fixture=$(cd "$(dirname "$0")" && pwd -P)
archive=$(dirname "$fixture")
repo=${PULSE_REPO:?Pinned ComfyArt checkout with built dist}
frozen=${PULSE_FROZEN_ARCHIVE:?Archive root containing the frozen Lovart receipt and PNG}
out=$(realpath -m "${1:?Fresh replay output directory}")
python=${PULSE_PYTHON:-/workspace/.comfyart-test/bin/python}
runtime=${PULSE_RUNTIME_SITE:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
chromium=${PULSE_CHROMIUM:-/usr/bin/chromium}
test ! -e "$out"
cd "$repo"
export GIT_NO_LAZY_FETCH=1
test -z "$(git status --porcelain)"
diff -q <(git rev-parse HEAD HEAD^ HEAD^{tree} HEAD:dist) "$archive/candidate-pins.txt"
temp=$(mktemp -d /tmp/comfyart-pulse-portable.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir "$temp/home"
mkdir -m 700 "$out"
cc -Wall -Wextra -shared -fPIC "$fixture/loopback.c" -o "$temp/loopback.so" -ldl

env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" GATE=1 LD_PRELOAD="$temp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM="$chromium" \
  PULSE_FROZEN_ARCHIVE="$frozen" PULSE_MODE=recovery-loopback PULSE_EVIDENCE="$out" \
  PULSE_RECOVERED_RECEIPT="$archive/supplier-result.json" PYTHONPATH="$fixture:$repo/tests:$repo:$repo/..:$runtime" \
  "$python" -B "$fixture/playwright-replay.py" -p conftest -p no:cacheprovider -c "$repo/pyproject.toml" \
  -q -k start --tb=short --basetemp="$temp/pytest" --junitxml="$out/browser.xml" "$fixture/test_pulse_native.py" \
  2>&1 | tee "$out/browser.log"
