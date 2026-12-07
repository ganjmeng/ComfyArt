#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${1:?exact clean checkout}")
fixture=$(realpath -e "${2:?original imported anchor fixture}")
archive=$(realpath -e "${3:?historical two-stage fixture}")
loopback=$(realpath -e "${4:?shared loopback fixture}")
paid=$(realpath -e "${5:?accepted paid archive}")
out=$(realpath -m "${6:?fresh evidence directory}")
qa=$(command -v "${KUROBREW_QA_PYTHON:-/workspace/.comfyart-test/bin/python}")
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = 74cbd378a97faa655e626afdac1e5283ae80e7d4
test -r "$here/PAID-PIN.json"
tmp=$(mktemp -d /dev/shm/comfyart-paid-pixels.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home" "$tmp/replay"
cc -Wall -Wextra -shared -fPIC "$loopback/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
code=0
env -i HOME="$tmp/home" TMPDIR="$tmp" PATH="$PATH" LD_PRELOAD="$tmp/loopback.so" GATE=1 \
  KUROBREW_STAGE_ARTIFACTS="$tmp/replay" KUROBREW_ARCHIVED_PAID_DIR="$paid" \
  PYTHONPATH="$repo:$repo/..:$repo/tests:$here:$fixture:$archive:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  "$qa" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/replay_paid.py" 2>&1 | tee "$out/browser.log" || code=$?
for name in evidence.json paid-pixels-parity.json supplier-ledger.jsonl 01-intake.png 02-four-frame-quote.png 03-five-canvas-images.png; do
  if [[ -f "$tmp/replay/$name" ]]; then cp -- "$tmp/replay/$name" "$out/$name"; fi
done
exit "$code"
