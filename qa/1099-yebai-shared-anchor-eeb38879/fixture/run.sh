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
case "${YEB_REPLAY_PHASE:-quote}" in
    quote) test_file=test_yebai_quote_only.py ;;
    export) test_file=test_yebai_native_size.py ;;
    *) printf 'Unknown replay phase\n' >&2; exit 2 ;;
esac
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 GIT_NO_LAZY_FETCH=1 \
    COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    LD_PRELOAD="$tmp/loopback.so" POSTER_CHROMIUM="${COMFYART_QA_CHROMIUM:-/usr/bin/chromium}" MANUAL_QUOTE_OUT="$out" \
    YEB_PINNED_HEAD="$YEB_PINNED_HEAD" YEB_ANCHOR="$YEB_ANCHOR" YEB_BRIEF="$YEB_BRIEF" \
    YEB_MEDIA_RUN="$here/../live" \
    PYTHONPATH="$repo:$repo/..:$repo/tests:${COMFYART_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
    "${COMFYART_QA_PYTHON:-/workspace/.comfyart-test/bin/python}" -B "$here/playwright-replay.py" -c pyproject.toml -p conftest \
    -q -p no:cacheprovider --tb=short --color=no --basetemp="$tmp/browser" --junitxml="$out/browser.xml" \
    "$here/$test_file" "$@" 2>&1 | tee "$out/browser.log"
