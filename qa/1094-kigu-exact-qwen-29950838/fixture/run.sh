#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact candidate checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
mode=${3:-adapter}
archive=$(realpath -e "${KIGU_REVIEW_ARCHIVE:?path to review-assets checkout}")
arch="$archive/qa/offline1094-aeb91-logo"
source_image="$archive/911/before-after/lovart/originals/turn2-01-after-state.png"
qa=$(command -v "${KIGU_TEST_PYTHON:-python3}")
extra=${KIGU_EXTRA_PYTHONPATH:-}
pin=$(realpath -e "${KIGU_QWEN_PIN:-$here/archived-adapter-pin.json}")
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
"$qa" - "$repo" "$pin" "$mode" <<'PY'
from pathlib import Path
import json
import subprocess
import sys
repo, pin, mode = sys.argv[1:]
expected = json.loads(Path(pin).read_bytes())
pins = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
assert pins == [expected[key] for key in ("head", "tree", "dist")]
if mode != "adapter":
    assert expected["prompt_clauses"] and all(isinstance(clause, str) and clause for clause in expected["prompt_clauses"])
PY
tmp=$(mktemp -d /dev/shm/comfyart-kigu-qwen.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
selector=()
case "$mode" in
  adapter|dry)
    cc -Wall -Wextra -shared -fPIC "$arch/loopback.c" -o "$tmp/loopback.so" -ldl
    boundary=(LD_PRELOAD="$tmp/loopback.so" GATE=1)
    if [[ $mode == adapter ]]; then
      selector=(-k "test_qwen_adapter or test_qwen_official_price_only or test_qwen_live_gate")
    fi
    ;;
  quote)
    [[ ${KIGU_QWEN_PRICE_APPROVED:-no} == yes ]]
    proof=$(realpath -e "${KIGU_QWEN_DRY_RECEIPT:?Successful exact candidate dry receipt}")
    "$qa" - "$pin" "$proof" <<'PY'
from pathlib import Path
import json
import sys
pin, proof = (json.loads(Path(name).read_bytes()) for name in sys.argv[1:])
assert proof["pins"] == [pin[key] for key in ("head", "tree", "dist")]
assert proof["mode"] == "dry" and proof["verified"] is True and proof["start"]["selected"] == ["start"]
assert proof["supplier_model"] == "wavespeed-ai/qwen-image-2.0/edit"
assert proof["supplier_attempts"] == ["1:1"] and proof["supplier_uploads"] == 1
assert proof["actual_output_pixels"] == [2048, 2048] and proof["wallet_delta_usd"] == 0
assert proof["source"]["sha256"] == "8fbf521622f6e3fb8aca6bfaf406e5db555d99a87ae2c7583457cfa62a7319b1"
PY
    auth=$(realpath -e "${KUROBREW_PHASE2_AUTH_FILE:?Protected provider auth path}")
    boundary=(KUROBREW_PHASE2_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    ;;
  *) exit 2 ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${boundary[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$arch${extra:+:$extra}" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  POSTER_CHROMIUM=/usr/bin/chromium LOGO_ARTIFACTS="$out" LOGO_MODE=source LOGO_SOURCE="$source_image" \
  KIGU_QWEN_MODE="$mode" KIGU_QWEN_PIN="$pin" \
  "$qa" "$arch/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "${selector[@]}" "$here/replay_qwen.py" 2>&1 | tee "$out/browser.log"
