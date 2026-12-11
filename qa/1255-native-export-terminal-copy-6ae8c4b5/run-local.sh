#!/usr/bin/env bash
set -euo pipefail
umask 077
# usage: run-local.sh zh|en baseline|candidate outdir
lang=$1
stage=$2
out=$(realpath -m "$3")
if [[ "$lang" == en ]]; then
  here=/workspace/qa-1255/run-en
else
  here=/workspace/qa-1255/run
fi
if [[ "$stage" == candidate ]]; then
  checkout=/workspace/qa-1255/stage-candidate/ComfyArt
  pin=6ae8c4b54d546113f2218e8718a37f1db62b9ce9
else
  checkout=/workspace/qa-1255/stage-baseline/ComfyArt
  pin=c623efe5259d14b3224b5fe42a200aea316cf9fb
fi
source_dir=/workspace/qa-1257/inputs/live
prior_png=/workspace/qa-1257/inputs/prior
test "$(GIT_NO_LAZY_FETCH=1 git -C "$checkout" rev-parse HEAD)" = "$pin"
test -z "$(git -C "$checkout" status --porcelain)"
mkdir -m 700 "$out"
scratch=$(mktemp -d /tmp/ne.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir -m 700 "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$checkout"
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" LANG=C.UTF-8 LD_PRELOAD="$scratch/loopback.so" \
    PACKAGING_QA_OUT="$out" NAMED_EXPORT_SOURCE="$source_dir" NAMED_EXPORT_PRIOR_PNG="$prior_png" \
    NAMED_EXPORT_STAGE="$stage" NAMED_EXPORT_PIN="$pin" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$here:/workspace/.venv-review/lib/python3.13/site-packages" \
    COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
    /workspace/.venv-review/bin/python -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_named_exports.py" 2>&1 | tee "$out/browser.log"
