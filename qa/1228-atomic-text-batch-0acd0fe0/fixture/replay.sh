#!/usr/bin/env bash
set -euo pipefail
umask 077
usage='Usage: replay.sh <exact ComfyArt checkout> <baseline|candidate> <en|zh> <new output directory>'
if [[ $# != 4 ]]; then printf '%s\n' "$usage" >&2; exit 2; fi
checkout=$(realpath -e "$1")
mode=$2
language=$3
output=$(realpath -m "$4")
fixture=$(cd "$(dirname "$0")" && pwd)
case "$mode" in
  baseline)
    head=eeb3887955d1370b2a067c03f43f5b38f7113c69
    tree=5337dc4ef6b6a72abfe73065805bd2d7d178c17a
    dist=d97f6dc535852a6912faa0757e69d7127f85ca72
    ;;
  candidate)
    head=0acd0fe040f7c3cb731d0604bac4e43ee8c0fa19
    tree=9a67e74c990b8333e54d23f950c176c66614ca42
    dist=654de56285c3c2e002c545ac6ef3687eec26a50c
    ;;
  *) printf '%s\n' "$usage" >&2; exit 2 ;;
esac
case "$language" in en|zh) ;; *) printf '%s\n' "$usage" >&2; exit 2 ;; esac
test "$output" != "$checkout"
test ! -e "$output"
cd "$checkout"
test "$(git rev-parse HEAD HEAD^{tree} HEAD:dist | paste -sd' ' -)" = "$head $tree $dist"
git diff --quiet HEAD -- api bot dist src tests
photo=
if [[ -n ${COMFYART_TEXT_TARGET_IMAGE:-} ]]; then
    photo=$(realpath -e "$COMFYART_TEXT_TARGET_IMAGE")
fi
python=${PYTEST_PYTHON:-python3}
chromium=${COMFYART_TEXT_TARGET_CHROMIUM:-$(command -v chromium || true)}
dependencies=${COMFYART_TEST_DEPENDENCIES:-}
mkdir -p "$output/home"
scratch=$(mktemp -d /tmp/comfyart-text-replay.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
runtime_env=(
    "HOME=$output/home" "PATH=$PATH" "TMPDIR=$scratch" LANG=C.UTF-8
    "PYTHONPATH=$checkout:$checkout/..:$checkout/tests${dependencies:+:$dependencies}"
    PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1
    "COMFYART_TEXT_TARGET_OUT=$output" "COMFYART_TEXT_TARGET_LANG=$language"
    "COMFYART_TEXT_TARGET_IMAGE=$photo" "COMFYART_TEXT_TARGET_CHROMIUM=$chromium"
)
set +e
env -i "${runtime_env[@]}" "$python" -B -m pytest -c "$checkout/pyproject.toml" \
    -p conftest -q -p no:cacheprovider --tb=short --basetemp="$output/pytest" \
    --junitxml="$output/results.xml" "$fixture/test_e2e_update_shapes_text.py" >"$output/browser.log" 2>&1
result=$?
set -e
"$python" - "$output" "$mode" "$result" <<'PY'
from pathlib import Path
import json
import sys

output, mode, result = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
invalid_path = output / "invalid.json"
assert invalid_path.is_file(), "The browser did not reach the edit assertions. See browser.log."
invalid = json.loads(invalid_path.read_text())
if mode == "baseline":
    assert result == 1
    assert not invalid["wrong_image_target_reported_error"] and not invalid["mixed_batch_reported_error"]
    assert invalid["copy_changed_after_invalid_batch"] and invalid["image_signature_changed_after_invalid_batch"]
else:
    assert result == 0
    assert invalid["wrong_image_target_reported_error"] and invalid["mixed_batch_reported_error"]
    assert not invalid["copy_changed_after_invalid_batch"] and not invalid["image_signature_changed_after_invalid_batch"]
    receipt = json.loads((output / "receipt.json").read_text())
    assert receipt["source_verified_after_reopen"] and receipt["invalid_font_batch_left_all_records_unchanged"]
    assert receipt["supplier_tasks"] == receipt["new_cost_usd"] == 0
print(f"Verified {mode} replay: {output}")
PY
