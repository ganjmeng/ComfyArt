#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
base=$(realpath -e "${1:?Creator native replay fixture directory}")
repo=$(realpath -e "${2:?Clean ComfyArt checkout}")
originals=$(realpath -e "${3:?Directory with the three corrected paid PNGs}")
transport=$(realpath -e "${4:?Quote transport fixture directory}")
out=$(realpath -m "${5:?Fresh output directory}")
python=${YEBAI_TEST_PYTHON:-python3}
test ! -e "$out"
test -z "$(GIT_NO_LAZY_FETCH=1 git -C "$repo" --no-optional-locks status --porcelain 2>/dev/null)"

temp=$(mktemp -d /dev/shm/creator-choice.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir "$out" "$temp/home"
cc -shared -fPIC -O2 "$base/loopback.c" -o "$temp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" GATE=1 LD_PRELOAD="$temp/loopback.so" \
  LANG=C.UTF-8 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
  YEBAI_MODE=archived YEBAI_ARTIFACTS="$out" YEBAI_PAID_ORIGINALS="$originals" \
  YEBAI_CORRECTED_PLAN="$base/creator-corrected-plan.json" \
  YEBAI_LOVART_B="${YEBAI_LOVART_B:?Archived Lovart B original}" YEBAI_COVER_LAYOUT="${YEBAI_COVER_LAYOUT:-$here/cover_layout.json}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$base:$transport${YEBAI_TEST_PYTHONPATH:+:$YEBAI_TEST_PYTHONPATH}" \
  "$python" "$base/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$temp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no \
  "$here/${YEBAI_TEST_FILE:-test_creator_chat_reopen.py}" 2>&1 | tee "$out/browser.log"
