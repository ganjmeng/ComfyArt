#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact b53bd57 checkout}")
out=$(realpath -m "${2:?Fresh output path}")
mode=${3:-dry}
pin="$here/pins.json"
qa=${SONA_TEST_PYTHON:-python3}
extra=${SONA_TEST_PYTHONPATH:-}
case "$out/" in "$repo/"*) exit 2 ;; esac
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
test "$(git -C "$repo" rev-parse HEAD)" = b53bd57bace00add57b20f75f9b6a733c3fc2f0a
tmp=$(mktemp -d "${SONA_REPLAY_TMPDIR:-/dev/shm}/sona-real-planner.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
boundary=()
case "$mode" in
  dry) target=test_fence_limits_paid_planning_and_refuses_image_wire ;;
  official)
    auth=$(realpath -e "${SONA_PLANNER_AUTH:?Protected official DeepSeek credential file}")
    target=test_real_sona_planner
    boundary=(SONA_PLANNER_AUTH="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    if [[ -n ${SONA_PREVIOUS_PLANNER_RECEIPT:-} ]]; then
      previous=$(realpath -e "$SONA_PREVIOUS_PLANNER_RECEIPT")
      boundary+=(SONA_PREVIOUS_PLANNER_RECEIPT="$previous")
    fi
    ;;
  *) exit 2 ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${boundary[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here${extra:+:$extra}" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  SONA_OUT="$out" SONA_PINS="$pin" SONA_FROZEN="$here/frozen-brief.json" \
  "$qa" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/planner_audit.py::$target" 2>&1 | tee "$out/browser.log"
