#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "$1")
out=$(realpath -m "$2")
shift 2
tmp=$(mktemp -d /dev/shm/yebai-title-zip.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -shared -fPIC -O2 "$here/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 GIT_NO_LAZY_FETCH=1 \
  COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
  LD_PRELOAD="$tmp/loopback.so" POSTER_CHROMIUM="${COMFYART_QA_CHROMIUM:-/usr/bin/chromium}" \
  MANUAL_QUOTE_OUT="$out" TITLE_REPLAY_ORIGINAL="$TITLE_REPLAY_ORIGINAL" TITLE_REPLAY_PATCH="$TITLE_REPLAY_PATCH" \
  TITLE_REPLAY_ZIP="$TITLE_REPLAY_ZIP" TITLE_REPLAY_FROZEN="$TITLE_REPLAY_FROZEN" TITLE_REPLAY_PIN="$TITLE_REPLAY_PIN" \
  PYTHONPATH="$repo:$repo/..:$repo/tests:${COMFYART_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
  "${COMFYART_QA_PYTHON:-/workspace/.comfyart-test/bin/python}" -B "$here/playwright-replay.py" -c pyproject.toml -p conftest \
  -q -p no:cacheprovider --tb=short --color=no --basetemp="$tmp/browser" --junitxml="$out/browser.xml" \
  "$here/test_external_title.py" "$@" 2>&1 | tee "$out/browser.log"
