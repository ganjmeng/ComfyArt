#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "$1")
out=$(realpath -m "$2")
scratch=$(mktemp -d /dev/shm/linkedin-role-cold.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir -m 700 "$out" "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$scratch/home" TMPDIR="$scratch" LANG=C.UTF-8 GATE=1 \
  LD_PRELOAD="$scratch/loopback.so" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_CHROMIUM="${LINKEDIN_CHROMIUM:-/usr/bin/chromium}" LINKEDIN_OUT="$out" LINKEDIN_ARCHIVE="$LINKEDIN_ARCHIVE" \
  LINKEDIN_GRID="$LINKEDIN_GRID" LINKEDIN_GOLD="$LINKEDIN_GOLD" LINKEDIN_ROLE_PHASE=phase29 \
  PYTHONPATH="$here:$repo/tests:$repo:$repo/..:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  /workspace/.comfyart-test/bin/python "$here/playwright-replay.py" -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_linkedin_role_fit.py" 2>&1 | tee "$out/browser.log"
