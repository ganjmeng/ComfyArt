#!/usr/bin/env bash
set -euo pipefail
angle_artifacts="$(cd "$(dirname "$0")" && pwd)"
angle_test=tests/test_local_1002_main_headphones.py
angle_target="$angle_artifacts/test_main_headphones.py"
angle_deps=/workspace/ComfyArt/node_modules
angle_linked_deps=no
test "$(git rev-parse HEAD)" = 9db927553255a86a232e4efd698da977db7cac9e
git diff --quiet && git diff --cached --quiet
test ! -e "$angle_test" && test ! -L "$angle_test"
angle_cleanup() {
  if [ -L "$angle_test" ] && [ "$(readlink "$angle_test")" = "$angle_target" ]; then unlink "$angle_test"; fi
  if [ "$angle_linked_deps" = yes ] && [ -L node_modules ] && [ "$(readlink node_modules)" = "$angle_deps" ]; then unlink node_modules; fi
}
trap angle_cleanup EXIT
if [ ! -e node_modules ] && [ ! -L node_modules ]; then
  cmp package-lock.json /workspace/ComfyArt/package-lock.json
  ln -s "$angle_deps" node_modules
  angle_linked_deps=yes
fi
ln -s "$angle_target" "$angle_test"
env -i PATH="$PATH" PYTHONPATH="$PWD:$PWD/..:$angle_artifacts" PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD=/tmp/comfyart-1134-gate.2cvBhFYy/loopback.so /workspace/.comfyart-test/bin/python "$angle_artifacts/local_chromium.py" -s -q "$angle_test" --junitxml="$angle_artifacts/browser.xml" "$@" 2>&1 | tee "$angle_artifacts/browser.log"
