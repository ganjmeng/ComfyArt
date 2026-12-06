#!/usr/bin/env bash
set -euo pipefail
umask 077
artifacts="$(cd "$(dirname "$0")" && pwd)"
head="${1:?Expected git head}"
source_tree="${2:?Expected source tree}"
dist_tree="${3:?Expected built bundle tree}"
shift 3
test "$(git rev-parse HEAD)" = "$head"
test "$(git rev-parse HEAD^{tree})" = "$source_tree"
test "$(git rev-parse HEAD:dist)" = "$dist_tree"
git diff --quiet && git diff --cached --quiet
names=(test_exact_issue_brief.py test_reference_refusal.py test_managed_browser_receipts.py)
links=(tests/test_local_1138_bundle_exact.py tests/test_local_1138_refusal_exact.py tests/test_local_1156_receipt_exact.py)
for link in "${links[@]}"; do test ! -e "$link" && test ! -L "$link"; done
cleanup() { for i in "${!links[@]}"; do if [ -L "${links[i]}" ] && [ "$(readlink "${links[i]}")" = "$artifacts/${names[i]}" ]; then unlink "${links[i]}"; fi; done; }
trap cleanup EXIT
for i in "${!links[@]}"; do ln -s "$artifacts/${names[i]}" "${links[i]}"; done
preload="${POSTER_LOOPBACK_PRELOAD:-/tmp/comfyart-1134-gate.2cvBhFYy/loopback.so}"
test -r "$preload"
result_dir="${POSTER_ARTIFACTS:-$artifacts}"
mkdir -p "$result_dir/pytest-tmp"
env -i PATH="$PATH" PYTHONPATH="$PWD:$PWD/..:$artifacts" PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD="$preload" POSTER_SECONDS="${POSTER_SECONDS:-4}" POSTER_ARTIFACTS="$result_dir" \
 /workspace/.comfyart-test/bin/python "$artifacts/local_chromium.py" --basetemp="$result_dir/pytest-tmp" -s -q --tb=short "${links[@]}" "$@" --junitxml="$result_dir/browser.xml" 2>&1 | tee "$result_dir/browser.log"
