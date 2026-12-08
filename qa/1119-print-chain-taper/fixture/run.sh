#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Pinned ComfyArt checkout}")
supplier=$(realpath -e "${2:?Archived ComfyArt paid original}")
prior=$(realpath -e "${3:?Archived original-garment-print-layer.png}")
lovart=$(realpath -e "${4:?Archived Lovart original}")
out=$(realpath -m "${5:?Fresh evidence directory}")
[[ $# == 5 && ! -e "$out" ]]
test "$(git -C "$repo" rev-parse HEAD)" = cab4557fec223042f625e2ec28fa5f4b2fe2d815
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d "${PRINT_QA_TMP_ROOT:-/dev/shm}/ca-print-chain-taper.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$out" "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  PRINT_QA_OUT="$out" PRINT_QA_SUPPLIER="$supplier" PRINT_QA_PRIOR_LAYER="$prior" PRINT_QA_LOVART="$lovart" \
  PRINT_QA_CHROMIUM="${PRINT_QA_CHROMIUM:-/usr/bin/chromium}" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:${PRINT_QA_EXTRA_PYTHONPATH:-}" \
  "${PRINT_QA_PYTHON:-python}" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/test_chain_taper.py" \
  2>&1 | tee "$out/browser.log"
