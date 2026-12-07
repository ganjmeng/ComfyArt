#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${1:?exact clean checkout}")
arch=$(realpath -e "${2:?published 74cbd378 fixture directory}")
shared=$(realpath -e "${3:?shared loopback fixture containing loopback.c}")
out=$(realpath -m "${4:?fresh evidence path}")
qa=$(command -v "${KUROBREW_QA_PYTHON:-/workspace/.comfyart-test/bin/python}")
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = 74cbd378a97faa655e626afdac1e5283ae80e7d4
tmp=$(mktemp -d /dev/shm/comfyart-kurobrew.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
live=${KUROBREW_PHASE2_LIVE:-no}
price_only=${KUROBREW_PHASE2_PRICE_ONLY:-no}
case "$live:$price_only" in
  yes:no|no:yes)
    auth=$(realpath -e "${KUROBREW_PHASE2_AUTH_FILE:?protected provider auth path}")
    boundary=(KUROBREW_PHASE2_LIVE="$live" KUROBREW_PHASE2_PRICE_ONLY="$price_only"
      KUROBREW_PHASE2_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    if [[ $live == yes ]]; then
      [[ $out != /dev/shm && $out != /dev/shm/* ]]
      max=${KUROBREW_PHASE2_MAX_USD:?explicit media authorization limit}
      attempts="$here/.kurobrew-paid-attempts"
      mkdir -p -m 700 "$attempts"
      exec 9>"$attempts/live.lock"
      flock -n 9
      if compgen -G "$attempts/attempt-*.json" >/dev/null; then
        echo "A paid attempt is already recorded for this exact case. Reconcile its original task." >&2
        exit 73
      fi
      boundary+=(KUROBREW_PHASE2_MAX_USD="$max" KUROBREW_PHASE2_ATTEMPT_DIR="$attempts")
    fi
    ;;
  no:no)
    cc -Wall -Wextra -shared -fPIC "$shared/loopback.c" -o "$tmp/loopback.so" -ldl
    boundary=(LD_PRELOAD="$tmp/loopback.so" GATE=1 KUROBREW_PHASE2_DRY_CANCEL="${KUROBREW_PHASE2_DRY_CANCEL:-no}")
    ;;
  *) exit 2 ;;
esac
cd "$repo"
env -i HOME="$tmp/home" TMPDIR="$tmp" PATH="$PATH" "${boundary[@]}" \
  KUROBREW_STAGE_ARTIFACTS="$out" \
  PYTHONPATH="$repo:$repo/..:$repo/tests:$here:$arch:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  "$qa" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/replay.py" 2>&1 | tee "$out/browser.log"
