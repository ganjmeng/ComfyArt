#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact aeb91a66 checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
mode=${3:-dry}
archive=$(realpath -e "${KIGU_REVIEW_ARCHIVE:?path to review-assets checkout}")
arch="$archive/qa/offline1094-aeb91-logo"
source_image="$archive/911/before-after/lovart/originals/turn2-01-after-state.png"
qa=$(command -v "${KIGU_TEST_PYTHON:-python3}")
extra=${KIGU_EXTRA_PYTHONPATH:-}
test -f "$source_image"
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = aeb91a6678623fcecfd8976daae32b6205482a8b
case "$out/" in "$repo/"*) exit 2 ;; esac
tmp=$(mktemp -d /dev/shm/comfyart-kigu.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
case "$mode" in
  dry|dry-1920)
    cc -Wall -Wextra -shared -fPIC "$arch/loopback.c" -o "$tmp/loopback.so" -ldl
    boundary=(LD_PRELOAD="$tmp/loopback.so" GATE=1)
    ;;
  quote|live)
    auth=$(realpath -e "${KUROBREW_PHASE2_AUTH_FILE:?Protected provider auth path}")
    boundary=(KUROBREW_PHASE2_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    if [[ $mode == live ]]; then
      [[ $out != /dev/shm && $out != /dev/shm/* ]]
      [[ ${KIGU_LIVE_APPROVED:-no} == yes ]]
      max=${KIGU_LIVE_MAX_USD:?Explicit one-edit authorization cap}
      attempts="$here/.paid-attempts"
      mkdir -m 700 -p "$attempts"
      exec 9>"$attempts/live.lock"
      flock -n 9
      if compgen -G "$attempts/attempt-*.json" >/dev/null; then
        echo "A paid attempt exists; reconcile the original task." >&2
        exit 73
      fi
      boundary+=(KUROBREW_PHASE2_MAX_USD="$max" KUROBREW_PHASE2_ATTEMPT_DIR="$attempts")
    fi
    ;;
  *) exit 2 ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${boundary[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$arch${extra:+:$extra}" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  POSTER_CHROMIUM=/usr/bin/chromium LOGO_ARTIFACTS="$out" LOGO_MODE=source LOGO_SOURCE="$source_image" KIGU_SUPPLIER_MODE="$mode" \
  "$qa" "$arch/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/replay_kigu.py" 2>&1 | tee "$out/browser.log"
