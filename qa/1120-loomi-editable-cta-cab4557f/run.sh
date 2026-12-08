#!/usr/bin/env bash
set -euo pipefail
umask 077
if [[ $# != 4 ]]; then
  echo 'Usage: run.sh CHECKOUT PAID_BACKGROUND_PNG EXISTING_NATIVE_STICKERS_DIR NEW_OUTPUT_DIR' >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "$1")
background=$(realpath -e "$2")
stickers=$(realpath -e "$3")
out=$(realpath -m "$4")
python=$(command -v "${LOOMI_QA_PYTHON:-python3}")
extra=${LOOMI_QA_PYTHONPATH:-}
test ! -e "$out"
cd "$repo"
test -z "$(git status --porcelain)"
test "$(git rev-parse HEAD)" = cab4557fec223042f625e2ec28fa5f4b2fe2d815
mkdir -- "$out"
scratch=$(mktemp -d /dev/shm/loomi-mobile-edge.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir "$scratch/home"
cc -shared -fPIC "$here/loopback.c" -o "$scratch/loopback.so" -ldl
env -i HOME="$scratch/home" PATH="$PATH" LANG=C.UTF-8 TMPDIR="$scratch" \
  GATE=1 LD_PRELOAD="$scratch/loopback.so" LOOMI_BG="$background" LOOMI_STICKERS="$stickers" LOOMI_OUT="$out" \
  LOOMI_FOOTER_OPTION="${LOOMI_FOOTER_OPTION:-0}" \
  PYTHONPATH="$repo:$repo/..:$repo/tests${extra:+:$extra}" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  COMFYART_SKIP_NODE_TESTS=1 "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider \
  -q --tb=short --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_loomi_mobile_edge.py" \
  2>&1 | tee "$out/browser.log"
