#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
scratch=$(dirname "$root")
checkout="$scratch/comfyart-1196-reference-release-integration/ComfyArt"
head=3b3a9501ba7a81e903119369b84a3611ae765f9e
tree=20b0012ca1d57f305f36ea513a8ae603efd23111
dist=f9d6a49945c478717a7b8a9d667701a147f4cedb
candidate=45b5730fcecd13cb36a0d6520ad7fca63eab6c35
candidate_tree=6d7388e2c10a545fcb76fee3f3bc4b7b5fb5690a
out="$root/${1:?Results directory}"
mkdir "$out"
work=$(mktemp -d /dev/shm/ca1213-grip.XXXXXX)
trap 'rm -r -- "$work"' EXIT
repo="$work/ComfyArt"
mkdir "$repo" "$work/user"
export GIT_ALLOW_PROTOCOL=file GIT_NO_LAZY_FETCH=1
test "$(git -C "$checkout" rev-parse "$head" "$head^{tree}" "$head:dist" 2>"$work/pins.err" | paste -sd' ' -)" = "$head $tree $dist"
git -C "$checkout" archive "$head" api bot dist public src tests scripts timeline licenses __init__.py nodes.py pyproject.toml package.json requirements.txt 2>"$work/archive.err" | tar -xm -C "$repo"
git -C "$repo" apply "$scratch/comfyart-1214-45b5730f-editorial/revision.patch"
test "$(git hash-object "$repo/api/reviewed_html.py")" = 76e632b5eca766e3241642f5f4f5828a7fc3eb7e
printf '%s\n' "parent $head" "parent_tree $tree" "dist $dist" "candidate $candidate" "candidate_tree $candidate_tree" "candidate_api_reviewed_html 76e632b5eca766e3241642f5f4f5828a7fc3eb7e" > "$out/pins.txt"
fixture="$scratch/comfyart-1226-editable-path/browser"
cc -shared -fPIC -o "$work/loopback.so" "$fixture/loopback.c" -ldl
source="$scratch/comfyart-911-20261209-visual-replay/fixture-archive/qa/naive-illustration-jin-ri-xu-ming/flare/paid/supplier-original.png"
cd "$repo"
status=0
env -i PATH="$PATH" HOME="$work/user" TMPDIR="$work" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
  LD_PRELOAD="$work/loopback.so" COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
  PATH_QA_NODE_EDITOR="${PATH_QA_NODE_EDITOR:-0}" PATH_QA_OUT="$out" PATH_QA_MODE=candidate PATH_QA_PINS="$candidate $candidate_tree $dist" PATH_QA_SOURCE="$source" \
  PATH_QA_CHROMIUM=/usr/bin/chromium \
  PYTHONPATH="$repo:$work:$repo/tests:$root:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  /workspace/.comfyart-test/bin/python -B -m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider \
  -q --tb=short --confcutdir="$repo" --basetemp="$work/pytest" --junitxml="$out/browser.xml" \
  "$root/test_latest_grip.py" 2>&1 | tee "$out/browser.log" || status=$?
printf '%s\n' "$status" > "$out/exit.txt"
exit "$status"
