#!/usr/bin/env bash
set -euo pipefail
umask 077

harness="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass the ComfyArt checkout path.}"
revision="${2:?Pass its exact Git SHA.}"
result="${3:?Pass a new result directory.}"
expected="${4:?Pass expected Usage rows, one or two.}"
case "$expected" in
  1|2) ;;
  *) printf 'Expected Usage row count is 1 or 2.\n' >&2; exit 2 ;;
esac
python="$(realpath --no-symlinks "${USAGE_PYTHON:-$(command -v python3)}")"
chromium="$(realpath "${USAGE_CHROMIUM:-$(command -v chromium)}")"
extra_pythonpath="${USAGE_PYTHONPATH_EXTRA:-}"
test -x "$python" && test -x "$chromium"
mkdir "$result"
result="$(realpath "$result")"
cd "$checkout"
test "$(basename "$PWD")" = ComfyArt
test "$(git rev-parse HEAD)" = "$revision"
test "$(git rev-parse HEAD:dist)" = 143131059e869dd01577b7c86a2020e7967c7124
git diff --quiet && git diff --cached --quiet
runner=tests/test_local_usage_estimate_chromium.py
test ! -e "$runner" && test ! -L "$runner"
cleanup() {
    if test -L "$runner" && test "$(readlink "$runner")" = "$harness/test_usage_estimate_chromium.py"; then
        unlink "$runner"
    fi
}
trap cleanup EXIT
ln -s "$harness/test_usage_estimate_chromium.py" "$runner"
cc -shared -fPIC -O2 "$harness/loopback.c" -o "$result/loopback.so" -ldl
env -i PATH="$PATH" PYTHONPATH="$PWD:$PWD/..:$harness${extra_pythonpath:+:$extra_pythonpath}" \
  PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD="$result/loopback.so" \
  USAGE_CHROMIUM="$chromium" USAGE_ARTIFACTS="$result" USAGE_EXPECTED_ROWS="$expected" \
  "$python" "$harness/browser_runner.py" --basetemp="$result/pytest-tmp" \
  -q "$runner" --junitxml="$result/browser.xml" 2>&1 | tee "$result/browser.log"
