#!/usr/bin/env bash
set -euo pipefail
package="$(cd -- "$(dirname -- "$0")" && pwd)"
checkout="$(realpath "${1:?Pass the 48cb924c checkout.}")"
out="$(realpath -m "${2:?Pass a new results directory.}")"
test ! -e "$out"
case "$out/" in "$checkout/"*) exit 2 ;; esac
cd "$checkout"
test "$(git rev-parse HEAD)" = 48cb924cd8c21d04f86d7f0934ede8efc5942b69
test "$(git rev-parse HEAD^{tree})" = 3b2df108fcedfefdab97360c5dadea2a4b0b9012
test "$(git rev-parse HEAD:dist)" = 2be59ee38d4be7d57a5385239cb405d79ae049b1
git diff --quiet && git diff --cached --quiet
mkdir -p "$out"
cc -shared -fPIC -O2 "$package/fixture/loopback.c" -o "$out/loopback.so" -ldl
python="${PLACEMENT_PYTHON:-/workspace/.comfyart-test/bin/python}"
env -i PATH="$PATH" PYTHONPATH="$PWD/tests:$PWD:$PWD/..:$package/fixture" \
    PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD="$out/loopback.so" POSTER_SECONDS=4 POSTER_ARTIFACTS="$out" \
    "$python" "$package/fixture/local_chromium.py" -c pyproject.toml -p conftest \
    -o "cache_dir=$out/cache" --basetemp="$out/pytest-tmp" -s -q --tb=short \
    "$package/fixture/test_exact_issue_brief.py" --junitxml="$out/browser.xml" 2>&1 | tee "$out/browser.log"
