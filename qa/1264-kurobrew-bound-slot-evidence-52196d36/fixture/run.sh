#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
out=$(realpath -m "${1:?Provide a fresh output directory}")
object_store=$(realpath -e "${2:?Provide an exact Git object store or checkout .git}")
archive=$(realpath -e "${3:?Provide the review-assets archive root}")
test ! -e "$out"
head=${KURO_HEAD:-3ebc0e9101fc45d6ef566407f94cf4dbdd914d2b}
tree=${KURO_TREE:-d630bb24caaace85be3a99b15e8061617b97819b}
dist=${KURO_DIST:-0cb30f9ce364457fe2019ba1dfae84ec100d6083}
[[ "$head" =~ ^[0-9a-f]{40}$ && "$tree" =~ ^[0-9a-f]{40}$ && "$dist" =~ ^[0-9a-f]{40}$ ]]
pins="$head $tree $dist"
export GIT_NO_LAZY_FETCH=1
root=$(mktemp -d "${KURO_TMP_ROOT:-/dev/shm}/kurobrew-review.XXXXXX")
trap 'rm -r -- "$root"' EXIT
repo="$root/ComfyArt"
temporary_store="$root/source.git"
git init --quiet --bare "$temporary_store"
python3 - "$object_store/objects" > "$temporary_store/objects/info/alternates" <<'PY'
from collections import deque
from pathlib import Path
import sys

pending = deque([Path(sys.argv[1])])
seen = set()
while pending:
    objects = pending.popleft().resolve()
    if objects in seen or not objects.is_dir():
        continue
    seen.add(objects)
    print(objects)
    alternates = objects / 'info' / 'alternates'
    if alternates.is_file():
        pending.extend(objects / name for name in alternates.read_text().splitlines() if name)
PY
test "$pins" = "$(git --git-dir="$temporary_store" rev-parse "$head" "$head^{tree}" "$head:dist" 2>"$root/git.log" | paste -sd' ' -)"
mkdir "$out" "$root/home" "$repo"
git --git-dir="$temporary_store" archive "$head" \
  api bot dist public src tests scripts timeline licenses __init__.py nodes.py pyproject.toml package.json requirements.txt \
  2>>"$root/git.log" | tar -x -C "$repo"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$root/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$root/home" TMPDIR="$root" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
  GATE=1 LD_PRELOAD="$root/loopback.so" PYTHONDONTWRITEBYTECODE=1 \
  COMFYART_SKIP_NODE_TESTS=1 COMFYART_LLM_MAX_ATTEMPTS=1 POSTER_CHROMIUM="${KURO_CHROMIUM:-/usr/bin/chromium}" \
  KURO_PINS="$pins" KURO_ARCHIVE_ROOT="$archive" KURO_OUT="$out" KURO_CONTRACT="${KURO_CONTRACT:-1}" \
  KURO_EXPECT_REVIEW_COPY="${KURO_EXPECT_REVIEW_COPY:-0}" \
  PYTHONPATH="$repo/tests:$repo:$root:${KURO_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
  "${KURO_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}" "$here/playwright-replay.py" \
  -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --basetemp="$root/pytest" \
  --junitxml="$out/browser.xml" --tb=short "$here/test_kurobrew_review.py" "${@:4}" \
  2>&1 | tee "$out/browser.log"
