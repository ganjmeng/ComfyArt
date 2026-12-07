#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Provide the exact UI candidate checkout}")
out=$(realpath -m "${2:?Provide a new result directory}")
case_name=${3:?Choose on, default, or english}
test ! -e "$out"
prior=/workspace/scratch/comfyart-1096-a-label-visible-ink
native=/workspace/scratch/comfyart-1096-replay/publish-3a0
repin=/workspace/scratch/comfyart-1096-official-quote-repin
transport=/workspace/scratch/comfyart-1109-sona-official-quote
review=/workspace/scratch/comfyart-1096-label-repair-review
py=/workspace/.comfyart-test/bin/python
case "$out/" in "$repo/"*|"$prior/"*) exit 2 ;; esac
case "$case_name" in
    on|default) test_fn=test_native_a_blend_edges_replays_exact_paid_response ;;
    english) test_fn=test_english_control_stays_with_mask_edit ;;
    *) exit 2 ;;
esac
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD HEAD^{tree} HEAD:dist HEAD^)" = "$(jq -r '.head,.tree,.dist,.parent' "$here/ui-pin.json")"
temp=$(mktemp -d /dev/shm/comfyart-blend-edges.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir -m 700 "$out" "$temp/home"
cc -shared -fPIC -O2 "$native/loopback.c" -o "$temp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" GATE=1 LD_PRELOAD="$temp/loopback.so" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$prior/live-fixture:$prior:$native:$repin:$transport:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  LABEL_MODE=simulate LABEL_OUT="$out" LABEL_PLAN="$prior/plan.json" LABEL_PINS="$prior/pins.json" \
  LABEL_QUOTE="$prior/official-01/evidence.json" LABEL_ATTEMPT="$out/loopback-attempt.json" LABEL_MAX_USD=0.0585 \
  LABEL_APPROVED_SELECTION="$prior/selection-a.json" LABEL_PIXEL_VERIFIER="$review/verify_label_pixels.py" \
  PAID_A_EVIDENCE="$prior/live-01" BLEND_EDGES="$case_name" BLEND_UI_PIN="$here/ui-pin.json" \
  "$py" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$temp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_blend_edges_replay.py::$test_fn" 2>&1 | tee "$out/browser.log"
