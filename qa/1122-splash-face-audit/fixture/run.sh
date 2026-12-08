#!/usr/bin/env bash
set -euo pipefail

layout_dir=$(cd -- "$(dirname -- "$0")" && pwd)
repo=${COMFYART_REPO:?Set COMFYART_REPO to the pinned checkout}
python=${COMFYART_TEST_PYTHON:?Set COMFYART_TEST_PYTHON to the test environment Python}
alpha=${SPLASH_LAYOUT_ALPHA:?Set SPLASH_LAYOUT_ALPHA to the archived paid RGBA source}
out=${SPLASH_LAYOUT_OUT:?Set SPLASH_LAYOUT_OUT to a new absolute output directory}
background=${SPLASH_LAYOUT_BACKGROUND:?Set SPLASH_LAYOUT_BACKGROUND to the archived paid HiDream PNG}

test "$(git -C "$repo" rev-parse HEAD)" = 8a63b2368e60a4c612ddcf8ba09ce1bc4b938887
test "$(git -C "$repo" rev-parse HEAD:dist)" = f7b7ee9c088e78766b44d826d95896d4f3ec4d97
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d /dev/shm/sfa.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir "$tmp/home" "$out"
cc -shared -fPIC -O2 "$layout_dir/loopback.c" -o "$tmp/guard.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/guard.so" \
  LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  SPLASH_LAYOUT_OUT="$out" SPLASH_LAYOUT_BACKGROUND="$background" SPLASH_LAYOUT_ALPHA="$alpha" \
  PYTHONPATH="$repo/tests:$repo:$repo/..${COMFYART_TEST_DEPS:+:$COMFYART_TEST_DEPS}" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$layout_dir/test_splash_native_face_fill.py"
