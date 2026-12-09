#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Path to the exact reviewed checkout}")
out=$(realpath -m "${2:?New evidence directory}")
archive=$(realpath -e "${3:?Root of verified original images}")
offline=${YTBANNER_OFFLINE:-0}
binding=
if [[ "$offline" != 1 ]]; then
  binding=$(realpath -e "${4:?Existing private WaveSpeed bindings file}")
fi
native=$(realpath -e "${YTBANNER_NATIVE_FIXTURE:-$here/../real-fixture-940e}")
shared=$(realpath -e "${YTBANNER_SHARED_FIXTURE:-$here/../../comfyart-1226-sona-phone-copy/public-safe/replay}")
expected=940e6df2e7a69820cd85f102ce93c4de076650bd
test "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" rev-parse HEAD)" = "$expected"
test -z "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" --no-optional-locks status --porcelain)"
mkdir -m 700 "$out"
scratch=$(mktemp -d /tmp/comfyart-loomi-external-vision.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home"
network_guard=
if [[ "$offline" == 1 ]]; then
  cc -Wall -Wextra -shared -fPIC "$native/harness/loopback.c" -o "$scratch/loopback.so" -ldl
  network_guard=$scratch/loopback.so
fi
cd "$checkout"
env -i PATH="$PATH" HOME="$scratch/home" TMPDIR="$scratch" LANG=C.UTF-8 \
    HTTPS_PROXY="${HTTPS_PROXY:-}" SSL_CERT_FILE="${SSL_CERT_FILE:-}" CODEX_PROXY_CERT="${CODEX_PROXY_CERT:-}" \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    YTBANNER_OUT="$out" PACKAGING_QA_OUT="$out" YTBANNER_ARCHIVE="$archive" \
    YTBANNER_BINDINGS="$binding" YTBANNER_CONTROL="$native/exact-01" YTBANNER_OFFLINE="$offline" LD_PRELOAD="$network_guard" \
    PYTHONPATH="$checkout/tests:$checkout:$checkout/..:$shared:$native:${YTBANNER_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
    "${YTBANNER_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}" -B -m pytest -c "$checkout/pyproject.toml" \
    -p conftest -q -p no:cacheprovider --tb=short --basetemp="$scratch/pytest" \
    --junitxml="$out/browser.xml" "$here/test_external_vision.py" 2>&1 | tee "$out/browser.log"
