#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$here")
repo="$scratch/comfyart-1096-one-job-dry/heartbeat/ComfyArt"
native="$scratch/comfyart-1096-replay/publish-3a0"
before="$scratch/comfyart-1092-kigu-before-transport"
quote="$scratch/comfyart-1109-sona-official-quote"
previous="$scratch/comfyart-1092-kigu-after-clean-scene/release-fixture"
helpers="$scratch/comfyart-1096-one-job-dry"
python=/workspace/.comfyart-test/bin/python
mode=${1:?dry or official}
out=$(realpath -m "${2:?Fresh evidence directory}")
[[ $# == 2 && "$out" == "$here/"* && ! -e "$out" ]]
[[ $(git -C "$repo" rev-parse HEAD) == a2f90b669d8188898140be9bc0967149b469a2b2 ]]
test -z "$(git -C "$repo" status --porcelain)"
temp=$(mktemp -d /tmp/ca1096final.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir -m 700 "$temp/home"
case "$mode" in
  dry)
    cc -shared -fPIC -O2 "$native/loopback.c" -o "$temp/loopback.so" -ldl
    marker="$out/dry-price-attempt.json"
    network=(GATE=1 LD_PRELOAD="$temp/loopback.so")
    ;;
  official)
    [[ "$out" == "$here/official-01" ]]
    auth=$(realpath -e "${MORNING_FINAL_AUTH_FILE:?Protected WaveSpeed auth file path}")
    dry=$(realpath -e "${MORNING_FINAL_DRY:?Verified dry Final receipt}")
    marker="$here/official-final-price-attempt.6a9e9877.a2f90b66.json"
    test ! -e "$marker"
    network=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" MORNING_FINAL_DRY="$dry")
    ;;
  *) exit 2 ;;
esac
mkdir -m 700 "$out"
cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" "${network[@]}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
  MORNING_FINAL_OUT="$out" MORNING_FINAL_MODE="$mode" MORNING_FINAL_MARKER="$marker" \
  MORNING_FINAL_ARCHIVE="$scratch/comfyart-911-frozen-evidence" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here/fixture:$native:$before:$quote:$previous:$helpers:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$temp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/fixture/test_morning_final.py" \
  2>&1 | tee "$out/browser.log"
