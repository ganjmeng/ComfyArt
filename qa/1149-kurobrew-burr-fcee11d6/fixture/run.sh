#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?exact clean fcee11d6 checkout}")
out=$(realpath -m "${2:?fresh evidence directory}")
mode=${3:-dry}
archive=$(realpath -e "${KUROBREW_PAID_ARCHIVE:?prior published paid evidence directory}")
fixture="$archive/fixture/prior"
transport="$archive/fixture/intake"
shared="$archive/fixture/loopback"
source_image="$archive/paid/04-grinder-vertical.png"
qa=$(command -v "${KUROBREW_QA_PYTHON:-/workspace/.comfyart-test/bin/python}")
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = fcee11d612f474a4b8d862c7b3c6b27e6d2f5c95
tmp=$(mktemp -d /dev/shm/comfyart-kurobrew-burr.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
case "$mode" in
  dry|dry_cancel)
    cc -Wall -Wextra -shared -fPIC "$shared/loopback.c" -o "$tmp/loopback.so" -ldl
    boundary=(LD_PRELOAD="$tmp/loopback.so" GATE=1)
    if [[ ${KUROBREW_BURR_REPLAY_PAID:-no} == yes ]]; then
      [[ $mode == dry ]]
      boundary+=(KUROBREW_BURR_REPLAY_SOURCE="$here/../paid")
    fi
    ;;
  quote|live)
    auth=$(realpath -e "${KUROBREW_PHASE2_AUTH_FILE:?protected provider auth path}")
    boundary=(KUROBREW_PHASE2_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    if [[ $mode == live ]]; then
      [[ $out != /dev/shm && $out != /dev/shm/* ]]
      [[ ${KUROBREW_BURR_APPROVED:-no} == yes ]]
      max=${KUROBREW_PHASE2_MAX_USD:?explicit one-edit authorization cap}
      attempts="$here/.paid-attempts"
      mkdir -p -m 700 "$attempts"
      exec 9>"$attempts/live.lock"
      flock -n 9
      if compgen -G "$attempts/attempt-*.json" >/dev/null; then
        echo "One paid attempt already exists for this probe; reconcile its task." >&2
        exit 73
      fi
      boundary+=(KUROBREW_PHASE2_MAX_USD="$max" KUROBREW_PHASE2_ATTEMPT_DIR="$attempts")
    fi
    ;;
  *) exit 2 ;;
esac
cd "$repo"
env -i HOME="$tmp/home" TMPDIR="$tmp" PATH="$PATH" "${boundary[@]}" \
  KUROBREW_STAGE_ARTIFACTS="$out" KUROBREW_BURR_MODE="$mode" KUROBREW_BURR_SOURCE="$source_image" \
  PYTHONPATH="$repo:$repo/..:$repo/tests:$here:$transport:$fixture:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  "$qa" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/replay_burr.py" 2>&1 | tee "$out/browser.log"
