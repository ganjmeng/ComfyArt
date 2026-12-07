#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
repo="$here/ComfyArt"
native=/workspace/scratch/comfyart-1092-replay/publish-cc6
fence=/workspace/scratch/comfyart-1096-one-job-dry
price_fence=/workspace/scratch/comfyart-1109-sona-official-quote
python=/workspace/.comfyart-test/bin/python
out=$(realpath -m "${1:?Fresh evidence directory}")
delayed=$(realpath -e "${2:-$here/delayed-03/evidence.json}")
dry=$(realpath -e "${3:-$here/cancel-fenced-03/evidence.json}")
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
pins=$(GIT_NO_LAZY_FETCH=1 "$python" -B "$here/verify_quote_ready.py" "$repo" "$here/scenario.json" "$delayed" "$dry")
read -r head scenario_sha <<< "$pins"
test ! -e "$here/official-price-dispatched.$head.$scenario_sha"
auth=$(realpath -e "${KIGU_AUTH_FILE:?Protected WaveSpeed auth file path}")
tmp=$(mktemp -d /dev/shm/comfyart-kigu-after-quote.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"

cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" \
  SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_CHROMIUM=/usr/bin/chromium KIGU_AFTER_MODE=cancel-official KIGU_AFTER_OUT="$out" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$native:$fence:$price_fence:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_after_once.py" 2>&1 | tee "$out/browser.log"
