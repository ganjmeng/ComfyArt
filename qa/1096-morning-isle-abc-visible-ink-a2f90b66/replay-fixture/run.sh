#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact a2f90b66 checkout}")
role=${2:?A or B}
out=$(realpath -m "${3:?Fresh result directory}")
python=/workspace/.comfyart-test/bin/python
native=/workspace/scratch/comfyart-1096-replay/publish-3a0
repin=/workspace/scratch/comfyart-1096-official-quote-repin
transport=/workspace/scratch/comfyart-1109-sona-official-quote
review=/workspace/scratch/comfyart-1096-label-repair-review
case "$role" in
  A) lane=/workspace/scratch/comfyart-1096-a-label-visible-ink; paid=live-01; selection=selection-a.json ;;
  B) lane=/workspace/scratch/comfyart-1096-b-label-visible-ink; paid=live-03; selection=selection-b.json ;;
  *) exit 2 ;;
esac
case "$out/" in "$repo/"*|"$lane/"*) exit 2 ;; esac
test ! -e "$out"
GIT_NO_LAZY_FETCH=1 "$python" -B "$repin/verify_candidate.py" "$repo" "$lane/pins.json"
tmp=$(mktemp -d /dev/shm/comfyart-morning-label-raw-replay.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -shared -fPIC -O2 "$native/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$lane/live-fixture:$lane:$native:$repin:$transport:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  LABEL_MODE=simulate LABEL_OUT="$out" LABEL_PLAN="$lane/plan.json" LABEL_PINS="$lane/pins.json" \
  LABEL_QUOTE="$lane/official-01/evidence.json" LABEL_ATTEMPT="$out/loopback-attempt.json" LABEL_MAX_USD=0.0585 \
  LABEL_APPROVED_SELECTION="$lane/$selection" LABEL_PIXEL_VERIFIER="$review/verify_label_pixels.py" \
  RAW_REPLAY_ROLE="$role" RAW_REPLAY_PAID="$lane/$paid" RAW_REPLAY_ARTIFACT_PINS="$here/artifact-pins.json" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_exact_raw_replay.py" 2>&1 | tee "$out/browser.log"
