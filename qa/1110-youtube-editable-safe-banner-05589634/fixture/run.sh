#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Path to the reviewed checkout}")
out=$(realpath -m "${2:?New evidence directory}")
archive=$(realpath -e "${3:?Root of the verified original images}")
expected=0558963430f43eadc8bac13fcac990f26a4c2257
test "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" rev-parse HEAD)" = "$expected"
test -z "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" status --porcelain)"
test ! -e "$out"
mkdir -p "$out"
scratch=$(mktemp -d /tmp/comfyart-youtube-native.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$here/harness/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$checkout"
env -i PATH="$PATH" HOME="$scratch/home" TMPDIR="$scratch" LANG=C.UTF-8     GATE=1 LD_PRELOAD="$scratch/loopback.so" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1     COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM="${YTBANNER_CHROMIUM:-/usr/bin/chromium}"     YTBANNER_OUT="$out" YTBANNER_ARCHIVE="$archive"     PYTHONPATH="$checkout/tests:$checkout:$checkout/..:${YTBANNER_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}"     "${YTBANNER_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}" "$here/harness/playwright-replay.py"     -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short     --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_native_safe_banner.py" 2>&1 | tee "$out/browser.log"
