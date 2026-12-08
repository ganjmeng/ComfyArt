#!/usr/bin/env bash
set -euo pipefail
umask 077
native=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$native")
repo=$(pwd)
mode=${1:?stock-dry, guarded-dry or official}
output=$(realpath -m "${2:?Fresh output directory}")
shared=$(realpath -e "${NAIVE_SHARED_QUOTE_FIXTURE:?Existing shared quote harness}")
[[ ! -e "$output" && $(git rev-parse HEAD) == 9db927553255a86a232e4efd698da977db7cac9e ]]
git diff --quiet && git diff --cached --quiet
case "$mode" in
    stock-dry|guarded-dry)
        network=(GATE=1 LD_PRELOAD="$root/loopback.so")
        ;;
    official)
        auth=$(realpath -e "${NAIVE_AUTH_FILE:?Protected auth file path}")
        proof=$(realpath -e "${NAIVE_DRY_GUARDED:?Verified guarded-dry evidence JSON}")
        marker="$root/native/one-official-naive-quote.9db92755.json"
        [[ "$output" == "$root/native/official-cancel-01" && ! -e "$marker" ]]
        network=(YTBANNER_AUTH_FILE="$auth" NAIVE_DRY_GUARDED="$proof" NAIVE_OFFICIAL_MARKER="$marker"
                 HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}")
        ;;
    *) exit 2 ;;
esac
mkdir -p "$output/home"
env -i HOME="$output/home" TMPDIR=/tmp PATH="$PATH" "${network[@]}" \
    NAIVE_NATIVE_MODE="$mode" NAIVE_NATIVE_OUT="$output" YTBANNER_MODE=cancel-board YTBANNER_OUT="$output" \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$repo/tests:$repo:$repo/..:$native:$shared${NAIVE_TEST_PYTHONPATH:+:$NAIVE_TEST_PYTHONPATH}" \
    "${NAIVE_PYTEST:-pytest}" -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short --show-capture=no \
    "$native/test_native_naive_quote.py" --basetemp "$output/pytest" --junitxml "$output/browser.xml" 2>&1 | tee "$output/browser.log"
