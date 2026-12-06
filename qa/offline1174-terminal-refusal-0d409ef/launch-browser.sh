#!/usr/bin/env bash
set -euo pipefail
ref_artifacts="$(cd "$(dirname "$0")" && pwd)"
ref_sha="${1:?fixed source revision required}"
ref_test=tests/test_local_1138_reference_stop_owned.py
txt_test=tests/test_local_1138_text_normal_owned.py
ref_target="$ref_artifacts/test_reference_refusal.py"
txt_target="$ref_artifacts/test_exact_issue_brief.py"
test "$(git rev-parse HEAD)" = "$ref_sha"
git diff --quiet && git diff --cached --quiet
for ref_link in "$ref_test" "$txt_test"; do
  test ! -e "$ref_link" && test ! -L "$ref_link"
done
ref_cleanup() {
  if [ -L "$ref_test" ] && [ "$(readlink "$ref_test")" = "$ref_target" ]; then unlink "$ref_test"; fi
  if [ -L "$txt_test" ] && [ "$(readlink "$txt_test")" = "$txt_target" ]; then unlink "$txt_test"; fi
}
trap ref_cleanup EXIT
ln -s "$ref_target" "$ref_test"
ln -s "$txt_target" "$txt_test"
env -i PATH="$PATH" PYTHONPATH="$PWD:$PWD/..:$ref_artifacts" PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD=/tmp/comfyart-1134-gate.2cvBhFYy/loopback.so /workspace/.comfyart-test/bin/python "$ref_artifacts/local_chromium.py" -s -q "$ref_test" "$txt_test" --junitxml="$ref_artifacts/browser.xml" 2>&1 | tee "$ref_artifacts/browser.log"
