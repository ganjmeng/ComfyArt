#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
out=$(realpath -m "${1:?Provide a fresh output directory}")
object_store=$(realpath -e "${2:?Provide an exact Git object store or checkout .git}")
archive=$(realpath -e "${3:?Provide the review-assets archive root}")
test ! -e "$out"
head=f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679
pins='f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679 d5e3ace85cdf2da84a95cdda01882d93d053fec1 654de56285c3c2e002c545ac6ef3687eec26a50c'
export GIT_NO_LAZY_FETCH=1
test "$pins" = "$(git --git-dir="$object_store" rev-parse "$head" "$head^{tree}" "$head:dist" | paste -sd' ' -)"
root=$(mktemp -d "${KURO_TMP_ROOT:-/dev/shm}/kurobrew-review.XXXXXX")
trap 'rm -r -- "$root"' EXIT
repo="$root/ComfyArt"
mkdir "$out" "$root/home" "$repo"
git --git-dir="$object_store" archive "$head" \
  api bot dist public src tests scripts timeline licenses __init__.py nodes.py pyproject.toml package.json requirements.txt \
  | tar -x -C "$repo"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$root/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$root/home" TMPDIR="$root" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
  GATE=1 LD_PRELOAD="$root/loopback.so" PYTHONDONTWRITEBYTECODE=1 \
  COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM="${KURO_CHROMIUM:-/usr/bin/chromium}" \
  KURO_PINS="$pins" KURO_ARCHIVE_ROOT="$archive" KURO_OUT="$out" \
  PYTHONPATH="$repo/tests:$repo:$root:${KURO_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
  "${KURO_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}" "$here/playwright-replay.py" \
  -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --basetemp="$root/pytest" \
  --junitxml="$out/browser.xml" --tb=short --show-capture=no "$here/test_kurobrew_review.py" \
  2>&1 | tee "$out/browser.log"
