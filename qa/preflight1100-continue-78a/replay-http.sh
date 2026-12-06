#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture="$(cd "$(dirname "$0")" && pwd)"
checkout="$(realpath "${1:?Pass the candidate checkout}")"
result="$(realpath -m "${2:?Pass a new result directory}")"
python="${POSTER_PYTHON:-$(command -v python3)}"
case "$result/" in "$checkout/"*) exit 2 ;; esac
test ! -e "$result"
mkdir -p "$result"
cd "$checkout"
test "$(git rev-parse HEAD)" = 78aaa65fe58c47f4094409b9fd74682a6b6d1274
test "$(git rev-parse HEAD^{tree})" = dbae1797df97fc89c6035a7d9e66b486c9af86f2
test "$(git rev-parse HEAD:dist)" = e3b98d45348a7b7222b320075bc2f4287c257f87
git diff --quiet && git diff --cached --quiet
cc -shared -fPIC -O2 "$fixture/loopback.c" -o "$result/loopback.so" -ldl
env -i PATH="$PATH" LANG=C.UTF-8 GATE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$checkout/tests:$checkout:$checkout/.." LD_PRELOAD="$result/loopback.so" "$python" -m pytest -q -s -p conftest -c pyproject.toml --tb=short -o "cache_dir=$result/cache" --basetemp="$result/pytest" --junitxml="$result/results.xml" "$fixture/test_continue_quantity_audit.py" 2>&1 | tee "$result/results.log"
