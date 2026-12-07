#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo="$here/ComfyArt"
out=$(realpath -m "${1:?Fresh evidence directory}")
mode=${2:?frozen, frozen-delayed, archived, quote-dry or quote-official}
transport=/workspace/scratch/comfyart-1109-sona-official-quote
python=/workspace/.comfyart-test/bin/python
test ! -e "$out"
tmp=$(mktemp -d /dev/shm/comfyart-1100-stage-one.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
case "$mode" in
  frozen|frozen-delayed|archived|quote-dry)
    cc -shared -fPIC -O2 "$here/loopback.c" -o "$tmp/loopback.so" -ldl
    net=(GATE=1 LD_PRELOAD="$tmp/loopback.so")
    if [ "$mode" = archived ]; then
      originals=$(realpath -e "${3:?Directory containing the three exact archived paid PNGs}")
      net+=(YEBAI_PAID_ORIGINALS="$originals")
    fi
    ;;
  quote-official)
    test -e "$here/quote-dry/evidence.json"
    "$python" -c 'import json, sys; e=json.load(open(sys.argv[1])); assert e["verified"] and e["stopped_at"]=="native_quote_cancelled" and e["official_price"] is False' "$here/quote-dry/evidence.json"
    auth=$(realpath -e "${YEBAI_AUTH_FILE:?Protected auth file path}")
    net=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    ;;
  *) exit 2 ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${net[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$transport:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 POSTER_CHROMIUM=/usr/bin/chromium \
  YEBAI_MODE="$mode" YEBAI_ARTIFACTS="$out" \
  "$python" "$here/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest \
  -q -p no:cacheprovider --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" \
  --tb=short "$here/test_creator_replay.py" 2>&1 | tee "$out/browser.log"
