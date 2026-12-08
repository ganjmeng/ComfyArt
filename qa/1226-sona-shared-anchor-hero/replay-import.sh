#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "$1")
output=$(realpath -m "$2")
source=$(realpath -e "$3")
shared=$(realpath -e "$4")
python=${SONA_PYTHON:-python3}
pythonpath=${SONA_EXTRA_PYTHONPATH:-}
cd "$checkout"
export GIT_NO_LAZY_FETCH=1
test "$(git rev-parse HEAD)" = 5688c56103d6388a81ae0fdb6419568218dfa175
test "$(git rev-parse HEAD:dist)" = c7a39b9c4fd499ae46f86c6a9ba21cbec3f531da
test -z "$(git --no-optional-locks status --porcelain)"
mkdir -m 700 "$output"
temp=$(mktemp -d /dev/shm/sona-shared-anchor.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir -m 700 "$temp/home"
cc -shared -fPIC -O2 "$shared/loopback.c" -o "$temp/loopback.so" -ldl
env -i HOME="$temp/home" PATH="$PATH" TMPDIR="$temp" LANG=C.UTF-8 GATE=1 LD_PRELOAD="$temp/loopback.so" \
  PACKAGING_QA_OUT="$output" SONA_PAID="$source" PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$shared:$pythonpath" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  "$python" -B -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$temp/pytest" --junitxml="$output/browser.xml" "$here/test_import_reference.py"
