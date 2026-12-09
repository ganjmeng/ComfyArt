#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "$1")
out=$(realpath -m "$2")
scratch=$(mktemp -d /dev/shm/sona-top-light.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir -m 700 "$out" "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$repo"
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" LANG=C.UTF-8 GATE=1 \
  LD_PRELOAD="$scratch/loopback.so" PACKAGING_QA_OUT="$out" SONA_BASELINE="$SONA_BASELINE" SONA_PAID="$SONA_PAID" \
  SONA_BASE_A="$SONA_BASE_A" SONA_LOVART="$SONA_LOVART" \
  PYTHONPATH="$repo:$repo/..:$repo/tests:$here:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  /workspace/.comfyart-test/bin/python -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_top_light.py" 2>&1 | tee "$out/browser.log"
