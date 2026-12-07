#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
mode=${3:?dry or official}
archive=$(realpath -e "${MORNING_ARCHIVE_FIXTURE:-$here/../../offline1096-3a03-banner}")
transport=$(realpath -e "${MORNING_QUOTE_TRANSPORT:-$here/../../1109-sona-specification-repair-b53bd57/fixture}")
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
expected=$'3a03eb76bf77f079939c1813f14947576d9a0689\n6f16bfa2d29c838c8f91f07ca611cbc2cd8a162b\nbeca1a027a80cf6b81d67917345eb996fc0692bc'
test "$(git -C "$repo" rev-parse HEAD 'HEAD^{tree}' HEAD:dist)" = "$expected"
tmp=$(mktemp -d "${MORNING_TMP_ROOT:-/dev/shm}/comfyart-morning-quote.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
case "$mode" in
  dry)
    cc -shared -fPIC -O2 "$archive/loopback.c" -o "$tmp/loopback.so" -ldl
    net=(GATE=1 LD_PRELOAD="$tmp/loopback.so")
    ;;
  official)
    auth=$(realpath -e "${MORNING_AUTH_FILE:?Protected auth file path}")
    test ! -e "$here/official-price-dispatched"
    net=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    ;;
  *) exit 2 ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${net[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$archive:$transport${MORNING_PYTHONPATH:+:$MORNING_PYTHONPATH}" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  MORNING_MODE="$mode" MORNING_OUT="$out" \
  "${MORNING_PYTHON:-python3}" -m pytest -c "$repo/pyproject.toml" -p conftest \
  -q -p no:cacheprovider --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" \
  --tb=short "$here/test_morning_quote.py" 2>&1 | tee "$out/browser.log"
