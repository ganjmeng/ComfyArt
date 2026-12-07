#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
archive=$(dirname "$here")
repo=$(realpath -e "${1:?Pinned ComfyArt checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
lane=${3:-none}
python=${YEBAI_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}
quote_fixture=${YEBAI_QUOTE_FIXTURE:-/workspace/scratch/comfyart-1109-sona-official-quote}
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d "${YEBAI_REPLAY_TEMP:-/tmp}/comfyart-1100-guarded.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
case "$lane" in
  none|synthetic)
    cc -shared -fPIC -Wall -Wextra "$archive/loopback.c" -o "$tmp/loopback.so" -ldl
    net=(GATE=1 LD_PRELOAD="$tmp/loopback.so")
    ;;
  live)
    test "${YEBAI_RUN_LIVE:-no}" = yes
    case "$out/" in /tmp/*|/dev/shm/*|"$repo/"*) exit 2 ;; esac
    auth=$(realpath -e "${YEBAI_AUTH_FILE:?Protected WaveSpeed auth file path}")
    net=(YEBAI_RUN_LIVE=yes SONA_AUTH_FILE="$auth" HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
    ;;
  *) exit 2 ;;
esac
if [[ "$lane" != none ]]; then
  official=$(realpath -e "${YEBAI_OFFICIAL_QUOTE:?Verified official canceled quote receipt path}")
  : "${YEBAI_OFFICIAL_QUOTE_SHA256:?Verified receipt SHA-256}"
  attempts="$out/attempts"
  if [[ "$lane" == live ]]; then
    attempts="$here/.stage-one-paid-attempt-b0d10906"
    mkdir -m 700 -p "$attempts"
    exec 9>"$attempts/run.lock"
    flock -n 9
    ! find "$attempts" -maxdepth 1 -name 'board-*.json' | grep -q .
  fi
  net+=(YEBAI_ATTEMPT_DIR="$attempts" YEBAI_OFFICIAL_QUOTE="$official"
        YEBAI_OFFICIAL_QUOTE_SHA256="$YEBAI_OFFICIAL_QUOTE_SHA256")
fi
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" "${net[@]}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$archive:$quote_fixture${YEBAI_TEST_PYTHONPATH:+:$YEBAI_TEST_PYTHONPATH}" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 POSTER_CHROMIUM=/usr/bin/chromium \
  YEBAI_MODE=frozen YEBAI_RELEASE_MODE="$lane" YEBAI_ARTIFACTS="$out" \
  "$python" "$archive/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest \
  -q -p no:cacheprovider --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" \
  --tb=short "$here/native-overlay/test_creator_replay.py" 2>&1 | tee "$out/browser.log"
