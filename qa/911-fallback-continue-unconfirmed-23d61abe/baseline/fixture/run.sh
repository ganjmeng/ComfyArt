#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# -ge 2 ]] || { printf 'Usage: bash run.sh CHECKOUT OUTPUT [PYTEST FILTER]\n' >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "$1")
out=$(realpath -m "$2")
shift 2
tmp=$(mktemp -d /dev/shm/nfq.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -shared -fPIC -O2 "$here/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 GIT_NO_LAZY_FETCH=1 \
    COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    LD_PRELOAD="$tmp/loopback.so" POSTER_CHROMIUM="${MASK_QA_CHROMIUM:-/usr/bin/chromium}" FALLBACK_QUOTE_OUT="$out" \
    CONTINUE_EXPECTATION="${CONTINUE_EXPECTATION:-repeat}" \
    PYTHONPATH="$repo:$repo/..:$repo/tests:${MASK_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
    "${MASK_QA_PYTHON:-/workspace/.comfyart-test/bin/python}" -B "$here/playwright-replay.py" -c pyproject.toml -p conftest \
    -q -p no:cacheprovider --tb=short --color=no --basetemp="$tmp/browser" --junitxml="$out/browser.xml" \
    "$here/test_native_mask_fallback.py" "$@" 2>&1 | tee "$out/browser.log"
