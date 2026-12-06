#!/usr/bin/env bash
set -euo pipefail
umask 077
harness="$(cd "$(dirname "$0")" && pwd)"
checkout="$(realpath "${1:?Pass exact checkout.}")"
expected="${2:?Pass full commit.}"
tree="${3:?Pass full tree.}"
dist="${4:?Pass full dist tree.}"
result="$(realpath -m "${5:?Pass a fresh output directory.}")"
shift 5
case "$result/" in "$checkout/"*) exit 2 ;; esac
[ ! -e "$result" ]
mkdir -p "$result"
cd "$checkout"
[[ "$(git rev-parse HEAD)" == "$expected" ]]
[[ "$(git rev-parse 'HEAD^{tree}')" == "$tree" ]]
[[ "$(git rev-parse HEAD:dist)" == "$dist" ]]
git diff --quiet && git diff --cached --quiet
cc -shared -fPIC -O2 "$harness/loopback.c" -o "$result/loopback.so" -ldl
python="${POSTER_PYTHON:-$(command -v python3)}"
extra="${POSTER_EXTRA_PYTHONPATH:-}"
env -i PATH="$PATH" PYTHONPATH="$checkout/tests:$checkout:$checkout/..:$harness${extra:+:$extra}" \
  PYTHONDONTWRITEBYTECODE=1 GATE=1 LD_PRELOAD="$result/loopback.so" CONTINUE_HTTP_OUT="$result" \
  "$python" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -s --tb=short \
  -o "cache_dir=$result/pytest-cache" --basetemp="$result/pytest-tmp" \
  --junitxml="$result/results.xml" "$harness/test_continue_http.py" "$@" 2>&1 | tee "$result/results.log"
