#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact candidate checkout}")
out=$(realpath -m "${2:?Fresh durable evidence directory}")
pin=$(realpath -e "${KIGU_QWEN_PIN:?Candidate pin}")
dry=$(realpath -e "${KIGU_QWEN_DRY_RECEIPT:?Successful candidate dry receipt}")
quote=$(realpath -e "${KIGU_QWEN_OFFICIAL_RECEIPT:?Successful candidate official quote receipt}")
auth=$(realpath -e "${KUROBREW_PHASE2_AUTH_FILE:?Protected provider auth path}")
cap=${KIGU_QWEN_LIVE_MAX_USD:?Explicit approved one-edit cap}
[[ ${KIGU_QWEN_LIVE_APPROVED:-no} == yes ]]
case "$out/" in "$repo/"*|/dev/shm/*|/tmp/*) exit 2 ;; esac
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
archive=$(realpath -e "${KIGU_REVIEW_ARCHIVE:?path to review-assets checkout}")
arch="$archive/qa/offline1094-aeb91-logo"
source_image="$archive/911/before-after/lovart/originals/turn2-01-after-state.png"
qa=$(command -v "${KIGU_TEST_PYTHON:-python3}")
extra=${KIGU_EXTRA_PYTHONPATH:-}
attempts="$here/.single-paid-attempt"
mkdir -m 700 -p "$attempts"
exec 9>"$attempts/live.lock"
flock -n 9
if compgen -G "$attempts/attempt-*.json" >/dev/null; then
  echo "This exact KIGU probe already attempted paid media; reconcile its original task." >&2
  exit 73
fi
tmp=$(mktemp -d /dev/shm/comfyart-kigu-qwen-live.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$arch${extra:+:$extra}" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  POSTER_CHROMIUM=/usr/bin/chromium LOGO_ARTIFACTS="$out" LOGO_MODE=source LOGO_SOURCE="$source_image" \
  HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}" KUROBREW_PHASE2_AUTH_FILE="$auth" \
  KIGU_QWEN_MODE=live KIGU_QWEN_PIN="$pin" KIGU_QWEN_DRY_RECEIPT="$dry" KIGU_QWEN_OFFICIAL_RECEIPT="$quote" \
  KIGU_QWEN_LIVE_APPROVED=yes KIGU_QWEN_LIVE_MAX_USD="$cap" KIGU_QWEN_LIVE_ATTEMPT_DIR="$attempts" \
  "$qa" "$arch/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/replay_qwen.py::test_logo_abstract_frozen_brief" \
  2>&1 | tee "$out/browser.log"
