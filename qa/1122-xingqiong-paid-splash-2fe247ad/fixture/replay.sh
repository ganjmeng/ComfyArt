#!/usr/bin/env bash
set -euo pipefail

layout_dir=$(cd -- "$(dirname -- "$0")" && pwd)
splash_dir=$(dirname -- "$layout_dir")
repo=${COMFYART_REPO:?Set COMFYART_REPO to the pinned checkout}
python=${COMFYART_TEST_PYTHON:?Set COMFYART_TEST_PYTHON to the test environment Python}
alpha=${SPLASH_LAYOUT_ALPHA:?Set SPLASH_LAYOUT_ALPHA to the archived paid RGBA source}
out=${SPLASH_LAYOUT_OUT:?Set SPLASH_LAYOUT_OUT to a new absolute output directory}
background=${SPLASH_LAYOUT_BACKGROUND:-"$splash_dir/supplier-original.png"}
background_sha=29cb1cc156e7be93535fe4dfd1fcb1f803e248dffe92f933714dc3d7a96901b9
wording=${SPLASH_LAYOUT_WORDING:-original}

case $(git -C "$repo" rev-parse 'HEAD^{tree}') in
  26f1339db2cb7e1df915320cee9d2839e790432f|eb0e641f4c8cb0a6623693b60a390ae02a4bc3ff) ;;
  *) exit 2 ;;
esac
test "$(git -C "$repo" rev-parse HEAD:dist)" = 67b4201d3b6ab1fc72daf591f1621183fb3db052
tmp=$(mktemp -d /tmp/ca1122splashlayout.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir "$tmp/home" "$out"
cc -shared -fPIC -O2 "$layout_dir/loopback.c" -o "$tmp/guard.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/guard.so" \
  LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 GIT_NO_LAZY_FETCH=1 \
  SPLASH_LAYOUT_OUT="$out" SPLASH_LAYOUT_BACKGROUND="$background" SPLASH_LAYOUT_WORDING="$wording" \
  SPLASH_LAYOUT_BACKGROUND_SHA="$background_sha" SPLASH_LAYOUT_ALPHA="$alpha" \
  PYTHONPATH="$repo/tests:$repo:$repo/..${COMFYART_TEST_DEPS:+:$COMFYART_TEST_DEPS}" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$layout_dir/test_splash_native_editable_copy.py"
