#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Exact checkout}")
out=$(realpath -m "${2:?New review directory}")
stage=${3:?baseline or candidate}
pin=${4:?Exact commit}
source_dir=$(realpath -e "${NAMED_EXPORT_SOURCE:-$here/../comfyart-911-frozen-evidence/qa/1100-yebai-paid-b0d10906/live}")
fixture=$(realpath -e "${NAMED_EXPORT_SHARED:-$here/../comfyart-1226-sona-inset/public-safe/replay}")
prior_png=$(realpath -e "${NAMED_EXPORT_PRIOR_PNG:-$here/../comfyart-1226-named-native-exports-reference/exact-01/native-1x}")
loopback=$(realpath -e "${NAMED_EXPORT_LOOPBACK:-$here/../comfyart-1226-artboard-preflight/real-fixture-940e/harness/loopback.c}")
if [[ "$stage" == candidate ]]; then
    test "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" rev-parse HEAD)" = "$pin"
fi
mkdir -m 700 "$out"
scratch=$(mktemp -d /dev/shm/ne.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir -m 700 "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$loopback" -o "$scratch/loopback.so" -ldl
cd "$checkout"
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" LANG=C.UTF-8 LD_PRELOAD="$scratch/loopback.so" \
    PACKAGING_QA_OUT="$out" NAMED_EXPORT_SOURCE="$source_dir" NAMED_EXPORT_PRIOR_PNG="$prior_png" \
    NAMED_EXPORT_STAGE="$stage" NAMED_EXPORT_PIN="$pin" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$fixture:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
    COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
    "${NAMED_EXPORT_PYTHON:-/workspace/.comfyart-test/bin/python}" -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_named_exports.py" 2>&1 | tee "$out/browser.log"
