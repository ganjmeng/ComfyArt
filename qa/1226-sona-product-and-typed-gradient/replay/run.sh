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
test_file=test_live_product.py
mkdir -m 700 "$out"
local_run=$(mktemp -d /dev/shm/comfyart-sona-real-planner.XXXXXX)
trap 'rm -r -- "$local_run"' EXIT
mkdir -m 700 "$local_run/home"
env -i HOME="$local_run/home" PATH="$PATH" TMPDIR="$local_run" LANG=C.UTF-8 PACKAGING_QA_OUT="$out" \
  HTTPS_PROXY="${HTTPS_PROXY:-}" SSL_CERT_FILE="${SSL_CERT_FILE:-}" \
  SONA_SKILL_ZIP="${SONA_SKILL_ZIP:-}" SONA_REQUIRE_DONE="${SONA_REQUIRE_DONE:-1}" \
  SONA_REVISION_BASELINE="${SONA_REVISION_BASELINE:-}" SONA_PRODUCT_PHASE="${SONA_PRODUCT_PHASE:-scale}" \
  SONA_PRODUCT_DRIVER="${SONA_PRODUCT_DRIVER:-composer}" \
  SONA_GRADIENT_TOOL="${SONA_GRADIENT_TOOL:-add_shape}" \
  SONA_PROVIDER_BINDINGS="$(realpath -e "$3")" SONA_PAID="$(realpath -e "$4")" PYTHONPATH="$PWD:$PWD/..:$PWD/tests:${SONA_TEST_FIXTURE:?}:${SONA_TEST_PYTHONPATH:-}" \
  COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  "${SONA_TEST_PYTHON:-python3}" -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$local_run/pytest" --junitxml="$out/browser.xml" "$here/$test_file" 2>&1 | tee "$out/browser.log"
