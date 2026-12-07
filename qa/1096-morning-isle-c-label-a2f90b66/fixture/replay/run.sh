#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact a2f90b66 checkout}")
out=$(realpath -m "${2:?Fresh result directory}")
python=/workspace/.comfyart-test/bin/python
prior=/workspace/scratch/comfyart-1096-c-label-quote
native=/workspace/scratch/comfyart-1096-replay/publish-3a0
repin=/workspace/scratch/comfyart-1096-official-quote-repin
transport=/workspace/scratch/comfyart-1109-sona-official-quote
review=/workspace/scratch/comfyart-1096-label-repair-review
case "$out/" in "$repo/"*|"$prior/"*) exit 2 ;; esac
test ! -e "$out"
GIT_NO_LAZY_FETCH=1 "$python" -B "$repin/verify_candidate.py" "$repo" "$prior/pins.json"
tmp=$(mktemp -d /dev/shm/comfyart-c-prior-negative.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -shared -fPIC -O2 "$native/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$prior/live-fixture:$prior:$native:$repin:$transport:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  LABEL_MODE=simulate LABEL_OUT="$out" LABEL_PLAN="$prior/plan.json" LABEL_PINS="$prior/pins.json" \
  LABEL_QUOTE="$prior/official-01/evidence.json" LABEL_ATTEMPT="$out/loopback-attempt.json" LABEL_MAX_USD=0.0585 \
  LABEL_APPROVED_SELECTION="$prior/selection-c.json" LABEL_PIXEL_VERIFIER="$review/verify_label_pixels.py" \
  PAID_C_EVIDENCE="$prior/live-01" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_first_paid_c_negative.py" 2>&1 | tee "$out/browser.log"
