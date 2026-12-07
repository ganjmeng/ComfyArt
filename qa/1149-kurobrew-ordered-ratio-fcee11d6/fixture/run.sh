#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${COMFYART:?Provide exact clean checkout}")
archive=$(realpath -e "${KUROBREW_ARCHIVE:?Provide published four-image evidence root}")
pin=$(realpath -e "${KUROBREW_PRODUCT_PIN:?Provide exact product pin JSON}")
out=$(realpath -m "${1:?Provide fresh output directory}")
qa=$(command -v "${KUROBREW_QA_PYTHON:-python3}")
extra=${KUROBREW_QA_PYTHONPATH:-}
(cd "$archive" && sha256sum --check "$here/ARCHIVE_SHA256SUMS")
cd "$repo"
test ! -e "$out"
test -z "$(git status --porcelain)"
tmp=$(mktemp -d "${KUROBREW_QA_TMP_ROOT:-/dev/shm}/comfyart-ordered-ratios.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home" "$tmp/replay"
cc -Wall -Wextra -shared -fPIC "$archive/fixture/loopback/loopback.c" -o "$tmp/loopback.so" -ldl
code=0
env -i HOME="$tmp/home" TMPDIR="$tmp" PATH="$PATH" LD_PRELOAD="$tmp/loopback.so" GATE=1 \
  KUROBREW_STAGE_ARTIFACTS="$tmp/replay" KUROBREW_ARCHIVED_PAID_DIR="$archive/paid" KUROBREW_PRODUCT_PIN="$pin" \
  PYTHONPATH="$repo:$repo/..:$repo/tests:$here:$archive/fixture/intake:$archive/fixture/prior:$archive/fixture/paid-replay${extra:+:$extra}" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  "$qa" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/replay_paid.py" 2>&1 | tee "$out/browser.log" || code=$?
for name in evidence.json paid-pixels-parity.json supplier-ledger.jsonl 01-intake.png 02-four-frame-quote.png 03-five-canvas-images.png; do
  if [[ -f "$tmp/replay/$name" ]]; then cp -- "$tmp/replay/$name" "$out/$name"; fi
done
test -z "$(git status --porcelain)"
exit "$code"
