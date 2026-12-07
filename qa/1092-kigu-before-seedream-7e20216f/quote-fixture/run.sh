#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${BEFORE_AFTER_CHECKOUT:?Exact clean product checkout}")
native=$(realpath -e "${BEFORE_AFTER_HARNESS:?Published shared harness directory}")
source=$(realpath -e "${BEFORE_AFTER_SOURCE:?Original supplier After JPEG}")
scenario=$(realpath -e "${BEFORE_AFTER_SCENARIO:-$here/scenario.json}")
action=${BEFORE_AFTER_ACTION:-start}
case "$action" in start|cancel) ;; *) exit 2 ;; esac
qa_python=$(command -v "${BEFORE_AFTER_QA_PYTHON:-python3}")
price_mode=${BEFORE_AFTER_PRICE_FENCE_MODE:-}
[[ -z "$price_mode" || "$action" == cancel ]]
case "$price_mode" in ''|dry|official) ;; *) exit 2 ;; esac
extra=${BEFORE_AFTER_TEST_PYTHONPATH:-}
out=$(realpath -m "${1:?Fresh local result directory}")
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /tmp/ca1092.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
network_env=()
if [[ "$price_mode" == official ]]; then
  auth=$(realpath -e "${BEFORE_AFTER_AUTH_FILE:?Provide private WaveSpeed credential file path}")
  rehearsal=$(realpath -e "${BEFORE_AFTER_REHEARSAL:?Provide verified fenced dry Cancel receipt}")
  network_env+=(SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" BEFORE_AFTER_REHEARSAL="$rehearsal")
else
  cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$tmp/loopback.so" -ldl
  network_env+=(GATE=1 LD_PRELOAD="$tmp/loopback.so")
  if [[ -n ${BEFORE_AFTER_CATALOG_OVERLAY:-} ]]; then
    overlay=$(realpath -e "$BEFORE_AFTER_CATALOG_OVERLAY")
    network_env+=(BEFORE_AFTER_CATALOG_OVERLAY="$overlay")
  fi
fi
if [[ -n "$price_mode" ]]; then
  marker=${BEFORE_AFTER_PRICE_MARKER:?Provide durable fresh attempt marker path}
  test ! -e "$marker"
  network_env+=(BEFORE_AFTER_PRICE_FENCE_MODE="$price_mode" BEFORE_AFTER_PRICE_MARKER="$marker")
fi
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${network_env[@]}" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
  BEFORE_AFTER_ARTIFACTS="$out" BEFORE_AFTER_SOURCE="$source" BEFORE_AFTER_SCENARIO="$scenario" BEFORE_AFTER_ACTION="$action" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$native${extra:+:$extra}" \
  "$qa_python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest \
  -q -p no:cacheprovider --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no \
  "$here/test_before_after_upload.py" 2>&1 | tee "$out/browser.log"
test -z "$(git -C "$repo" status --porcelain)"
