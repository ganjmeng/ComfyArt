#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd)
fixtures=${POSTER_EXISTING_FIXTURES:-/workspace/scratch/comfyart-1138-package-lineage}
checkout=${POSTER_CHECKOUT:-$fixtures/ComfyArt}
archive=$(realpath "${POSTER_ARCHIVE:-/workspace/scratch/comfyart-1138-authorized-replay}")
pins=$(realpath "${POSTER_ENFORCED_PINS:-$root/baseline-pin.json}")
output=$(realpath -m "${POSTER_QA_OUT:?Set a fresh output directory}")
count=${POSTER_EXPECT_USAGE_COUNT:?Set 4 for known red baseline or 2 for the new acceptance}
cd "$checkout"
git diff --quiet
git diff --cached --quiet
python - "$pins" <<'PY'
import json,subprocess,sys
p=json.load(open(sys.argv[1])); assert subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}','HEAD:dist'],text=True).splitlines()==[p[k] for k in ('head','tree','dist')]
PY
alias_test=tests/test_1138_independent_usage_replay.py
if [[ -e "$output" || -e "$alias_test" || -L "$alias_test" ]]; then
    exit 73
fi
mkdir -p "$output/home"
cc -shared -fPIC "$fixtures/loopback.c" -o "$output/loopback.so" -ldl
temp_dir=$(mktemp -d /tmp/ca45usage.XXXXXX)
ln -s "$root/test_usage_replay.py" "$alias_test"
trap 'unlink "$alias_test"; rmdir "$temp_dir" 2>/dev/null || true' EXIT
qa_python=/workspace/.comfyart-test/bin/python
extra=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages
env -i HOME="$output/home" TMPDIR="$temp_dir" PATH="$PATH" GATE=1 LD_PRELOAD="$output/loopback.so" \
  PYTHONPATH="$PWD:$PWD/..:$fixtures:$extra" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_MODE=archive POSTER_SECONDS=6 POSTER_CASE_MAX_USD=2 POSTER_QA_OUT="$output" POSTER_ARCHIVE="$archive" \
  POSTER_ENFORCED_PINS="$pins" POSTER_EXPECT_USAGE_COUNT="$count" \
  "$qa_python" -m pytest -q --tb=short "$alias_test" -o "cache_dir=$output/cache" --basetemp="$output/pytest" \
  --junitxml="$output/browser.xml" 2>&1 | tee "$output/browser.log"
