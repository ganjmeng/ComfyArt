#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
reuse=$(realpath -e "${5:?Existing LinkedIn crop fixture directory}")
checkout=$(realpath -e "${1:?Path to exact checkout}")
out=$(realpath -m "${2:?Path to new evidence directory}")
archive=$(realpath -e "${3:?Root of verified original images}")
grid=$(realpath -e "${4:?Directory of the archived native viewport-grid evidence}")
phase=${6:-phase29}
expected=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]]["pins"][0])' "$here/role-plans.json" "$phase")
test "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" rev-parse HEAD)" = "$expected"
test -z "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" --no-optional-locks status --porcelain)"
test ! -e "$out"
mkdir -p "$out"
scratch=$(mktemp -d "${LINKEDIN_TEST_TMP:-/dev/shm}/comfyart-linkedin-native.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$reuse/harness/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$checkout"
env -i PATH="$PATH" HOME="$scratch/home" TMPDIR="$scratch" LANG=C.UTF-8 \
    GATE=1 LD_PRELOAD="$scratch/loopback.so" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    POSTER_CHROMIUM="${LINKEDIN_CHROMIUM:-/usr/bin/chromium}" LINKEDIN_OUT="$out" LINKEDIN_ARCHIVE="$archive" \
    LINKEDIN_GRID="$grid" LINKEDIN_ROLE_PHASE="$phase" PYTHONPATH="$reuse:$checkout/tests:$checkout:$checkout/..:${LINKEDIN_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
    "${LINKEDIN_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}" "$reuse/harness/playwright-replay.py" \
    -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_linkedin_role_fit.py" 2>&1 | tee "$out/browser.log"
