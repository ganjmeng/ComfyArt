#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "$1")
out=$(realpath -m "$2")
cd "$checkout"
expected=${SONA_EXPECTED_HEAD:?Set the reviewed planning candidate commit}
test "$(GIT_NO_LAZY_FETCH=1 git rev-parse HEAD 2>/dev/null)" = "$expected"
test -z "$(GIT_NO_LAZY_FETCH=1 git --no-optional-locks status --porcelain 2>/dev/null)"
mkdir -m 700 "$out"
local_run=$(mktemp -d /dev/shm/comfyart-sona-real-planner.XXXXXX)
trap 'rm -r -- "$local_run"' EXIT
mkdir -m 700 "$local_run/home"
env -i HOME="$local_run/home" PATH="$PATH" TMPDIR="$local_run" LANG=C.UTF-8 PACKAGING_QA_OUT="$out" \
  HTTPS_PROXY="${HTTPS_PROXY:-}" SSL_CERT_FILE="${SSL_CERT_FILE:-}" \
  SONA_PROVIDER_BINDINGS="$3" PYTHONPATH="$PWD:$PWD/..:$PWD/tests:${SONA_TEST_FIXTURE:?}:${SONA_TEST_PYTHONPATH:-}" \
  COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  "${SONA_TEST_PYTHON:-python3}" -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$local_run/pytest" --junitxml="$out/browser.xml" "$here/test_live_planner.py" 2>&1 | tee "$out/browser.log"
