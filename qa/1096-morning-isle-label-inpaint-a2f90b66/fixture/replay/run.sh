#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact a2f90b66 checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
radius=${3:-0}
case "$radius" in 0|2|3|4|5|6) ;; *) exit 2 ;; esac
python=/workspace/.comfyart-test/bin/python
root=/workspace/scratch/comfyart-1096-label-inpaint-quote
native=/workspace/scratch/comfyart-1096-replay/publish-3a0
repin=/workspace/scratch/comfyart-1096-official-quote-repin
transport=/workspace/scratch/comfyart-1109-sona-official-quote
review=/workspace/scratch/comfyart-1096-label-repair-review
case "$out/" in "$repo/"*|"$root/"*) exit 2 ;; esac
test ! -e "$out"
GIT_NO_LAZY_FETCH=1 "$python" -B "$repin/verify_candidate.py" "$repo" "$root/pins.json"
tmp=$(mktemp -d /dev/shm/comfyart-morning-replay-paste.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -shared -fPIC -O2 "$native/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$root/live-fixture:$root:$native:$repin:$transport:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  LABEL_MODE=simulate LABEL_OUT="$out" LABEL_PLAN="$root/plan.json" LABEL_PINS="$root/pins.json" \
  LABEL_QUOTE="$root/official-01/evidence.json" LABEL_ATTEMPT="$out/loopback-attempt.json" LABEL_MAX_USD=0.1755 \
  LABEL_APPROVED_SELECTION="$review/selection.json" LABEL_PIXEL_VERIFIER="$review/verify_label_pixels.py" \
  LABEL_PAID="$root/live-01" LABEL_INWARD_RADIUS="$radius" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_paid_replay.py" 2>&1 | tee "$out/browser.log"
