#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact checkout}")
pin_file=$(realpath -e "${2:?Exact head/tree/dist JSON}")
out=$(realpath -m "${3:?Fresh evidence directory}")
mode=${4:?dry or official}
archive=/workspace/scratch/comfyart-1096-replay/publish-3a0
transport=/workspace/scratch/comfyart-1109-sona-official-quote
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
python=/workspace/.comfyart-test/bin/python
case "$mode" in dry|official) ;; *) exit 2 ;; esac
candidate_head=$(GIT_NO_LAZY_FETCH=1 "$python" -B "$here/verify_candidate.py" "$repo" "$pin_file")
if [ "$mode" = official ]; then
    delay_file=$(realpath -e "${5:?Native delayed-placement proof path}")
    "$python" -B "$here/verify_delay.py" "$pin_file" "$delay_file"
    auth=$(realpath -e "${MORNING_AUTH_FILE:?Protected auth file path}")
    test ! -e "$here/official-price-dispatched.$candidate_head"
fi
tmp=$(mktemp -d /dev/shm/comfyart-morning-quote.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
case "$mode" in
  dry)
    cc -shared -fPIC -O2 "$archive/loopback.c" -o "$tmp/loopback.so" -ldl
    net=(GATE=1 LD_PRELOAD="$tmp/loopback.so")
    ;;
  official)
    net=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" MORNING_DELAY_FILE="$delay_file")
    ;;
  *) exit 2 ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${net[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$archive:$transport:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  MORNING_MODE="$mode" MORNING_OUT="$out" MORNING_PIN_FILE="$pin_file" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest \
  -q -p no:cacheprovider --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" \
  --tb=short "$here/test_morning_quote.py" 2>&1 | tee "$out/browser.log"
