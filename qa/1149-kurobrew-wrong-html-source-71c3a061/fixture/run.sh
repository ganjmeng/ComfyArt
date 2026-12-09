#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
out=$(realpath -m "${1:?Provide a fresh output directory}")
object_store=$(realpath -e "${2:?Provide an exact Git object store or checkout .git}")
archive=$(realpath -e "${3:?Provide the review-assets archive root}")
test ! -e "$out"
head=71c3a061f1344e4110355b38df0807856865094a
pins='71c3a061f1344e4110355b38df0807856865094a 30bdea58385f5dac8c2b9e54072a0bdaa0fb669d 0cb30f9ce364457fe2019ba1dfae84ec100d6083'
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
  KURO_PINS="$pins" KURO_ARCHIVE_ROOT="$archive" KURO_OUT="$out" \
  PYTHONPATH="$repo/tests:$repo:$root:${KURO_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
  "${KURO_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}" "$here/playwright-replay.py" \
  -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --basetemp="$root/pytest" \
  --junitxml="$out/browser.xml" --tb=short "$here/test_kurobrew_review.py" "${@:4}" \
  2>&1 | tee "$out/browser.log"
