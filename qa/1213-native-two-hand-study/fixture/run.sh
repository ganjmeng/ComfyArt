#!/usr/bin/env bash
set -euo pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd -P)"
[[ $# == 3 ]] || { echo 'Usage: run.sh CHECKOUT PAID_ORIGINAL_PNG NEW_OUTPUT_DIRECTORY' >&2; exit 2; }
repo="$(realpath -e "$1")"
source="$(realpath -e "$2")"
out="$(realpath -m "$3")"
[[ ! -e "$out" ]]
python="$(command -v "${NATIVE_QA_PYTHON:-python3}")"
extra="${NATIVE_QA_PYTHONPATH:-}"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /dev/shm/ca-naive-grip.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
  NATIVE_SCALE_OUT="$out" NATIVE_SCALE_SOURCE="$source" \
  PYTHONPATH="$repo/tests:$repo:$repo/..${extra:+:$extra}" \
  "$python" "$here/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/test_native_scale.py" \
  2>&1 | tee "$out/browser.log"
