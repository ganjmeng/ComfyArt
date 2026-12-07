#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "${1:?Pinned clean ComfyArt checkout}")
out=$(realpath -m "${2:?Fresh results directory}")
pins=$(realpath -e "${3:?Source and dist pins JSON}")
legacy=$(realpath -e "${4:?Frozen Lovart anchor PNG}")
original=$(realpath -e "${5:?Actual paid ComfyArt anchor PNG}")
manifest=$(realpath -e "${6:?Repair raw manifest JSON}")
quote=$(realpath -e "${7:?Canceled official quote receipt JSON}")
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d "${SONA_REPLAY_TEMP:-/tmp}/comfyart-sona-spec-replay.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir "$tmp/home" "$out"
cc -Wall -Wextra -shared -fPIC "$fixture/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  SONA_OUT="$out" SONA_PINS="$pins" SONA_MODE=uploaded SONA_PROVIDER_MODE=start-dry SONA_PROOF_FAULT="${SONA_PROOF_FAULT:-control}" \
  SONA_EXPECT_LEGACY="${SONA_EXPECT_LEGACY:-no}" \
  SONA_REFERENCE_PNG="$legacy" SONA_REPAIR_REFERENCE_PNG="$original" SONA_SPEC_RAW_MANIFEST="$manifest" \
  SONA_SPEC_QUOTE_RECEIPT="$quote" SONA_SPEC_ATTEMPT="$out/loopback-attempt.json" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$fixture${SONA_TEST_PYTHONPATH:+:$SONA_TEST_PYTHONPATH}" \
  "${SONA_TEST_PYTHON:-python3}" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$fixture/quote_repair.py" 2>&1 | tee "$out/browser.log"
