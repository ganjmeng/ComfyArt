#!/usr/bin/env bash
set -euo pipefail
aura_artifacts="$(cd "$(dirname "$0")" && pwd)"
aura_link=tests/test_local_aura_exact_lovart_answers.py
aura_script="$aura_artifacts/test_aura_exact_choices.py"
test "$(git rev-parse HEAD)" = d146b0dbbbc9ae87cce3e7a3fcc5eeeba3024797
git diff --quiet && git diff --cached --quiet
test ! -e "$aura_link" && test ! -L "$aura_link"
ln -s "$aura_script" "$aura_link"
aura_cleanup() { if [ -L "$aura_link" ] && [ "$(readlink "$aura_link")" = "$aura_script" ]; then unlink "$aura_link"; fi; }
trap aura_cleanup EXIT
env -i PATH="$PATH" PYTHONPATH="$PWD:$PWD/..:$aura_artifacts" PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD=/tmp/comfyart-1134-gate.2cvBhFYy/loopback.so /workspace/.comfyart-test/bin/python "$aura_artifacts/local_chromium.py" -s -q "$aura_link" --junitxml="$aura_artifacts/browser.xml" 2>&1 | tee "$aura_artifacts/browser.log"
