#!/usr/bin/env bash
set -euo pipefail
umask 077
if [[ $# != 4 ]]; then
  echo 'Usage: run.sh CHECKOUT PAID_HERO_PNG PAID_SPECS_PNG NEW_OUTPUT_DIR' >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "$1")
hero=$(realpath -e "$2")
specs=$(realpath -e "$3")
out=$(realpath -m "$4")
python=$(command -v "${SONA_QA_PYTHON:-python3}")
extra=${SONA_QA_PYTHONPATH:-}
test ! -e "$out"
cd "$repo"
test -z "$(git status --porcelain)"
test "$(git rev-parse HEAD)" = cab4557fec223042f625e2ec28fa5f4b2fe2d815
mkdir -- "$out"
scratch=$(mktemp -d "${SONA_QA_TMP:-/dev/shm}/comfyart-sona-cta.XXXXXX")
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home"
cc -shared -fPIC "$here/loopback.c" -o "$scratch/loopback.so" -ldl
env -i HOME="$scratch/home" PATH="$PATH" LANG=C.UTF-8 TMPDIR="$scratch" \
    GATE=1 LD_PRELOAD="$scratch/loopback.so" SONA_CTA_HERO="$hero" SONA_CTA_PAID_SPECS="$specs" SONA_CTA_OUT="$out" \
    PYTHONPATH="$repo:$repo/..:$repo/tests${extra:+:$extra}" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
    COMFYART_SKIP_NODE_TESTS=1 "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider \
    -q --tb=short --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_sona_cta_specs.py" \
    2>&1 | tee "$out/browser.log"
