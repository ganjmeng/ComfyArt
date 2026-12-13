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
work=$(mktemp -d /dev/shm/ca1214-sign.XXXXXX)
trap 'rm -r -- "$work"' EXIT
repo="$work/ComfyArt"
out="$work/results"
durable="$root/${1:-release}"
mkdir "$repo" "$out" "$work/user" "$durable"
export GIT_ALLOW_PROTOCOL=file GIT_NO_LAZY_FETCH=1
test "$(git -C "$checkout" rev-parse "$head" "$head^{tree}" "$head:dist" 2>"$work/pins.err" | paste -sd' ' -)" = "$head $tree $dist"
git -C "$checkout" archive "$head" api bot dist public src tests scripts timeline licenses __init__.py nodes.py pyproject.toml package.json requirements.txt 2>"$work/archive.err" | tar -xm -C "$repo"
git -C "$repo" apply "$root/revision.patch"
test "$(git hash-object "$repo/api/reviewed_html.py")" = 76e632b5eca766e3241642f5f4f5828a7fc3eb7e
printf '%s\n' "parent $head" "parent_tree $tree" "dist $dist" "candidate $candidate" "candidate_api_reviewed_html 76e632b5eca766e3241642f5f4f5828a7fc3eb7e" > "$out/pins.txt"
status=0
(
fixture="$scratch/comfyart-1111-packaging-qa/current-publish/qa/product-packaging-native-befc01b/fixture"
cc -shared -fPIC -o "$work/loopback.so" "$fixture/loopback.c" -ldl
native="$scratch/comfyart-1111-native-carton"
crt="$scratch/comfyart-1136-native-synth-verified"
kairo="$scratch/comfyart-1085-native-browser-gate"
archive="$scratch/comfyart-911-20261209-visual-replay/fixture-archive"
type_proof="$scratch/comfyart-1106-native-type-hierarchy"
mcot_proof="$scratch/comfyart-1106-mcot-type-choice"
cd "$repo"
env -i HOME="$work/user" PATH="$PATH" TMPDIR="$work" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH="$repo:$work:$repo/tests:$native:$crt:$kairo:$type_proof:$scratch/comfyart-1226-artboard-review-preview:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  LD_PRELOAD="$work/loopback.so" COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 \
  COMFYART_CRT_OUT="$out" COMFYART_CRT_ARCHIVE="$archive" COMFYART_CRT_PACKAGE="$crt" \
  COMFYART_CARTON_OUT="$out" COMFYART_CARTON_PACKAGE="$scratch/comfyart-1111-carton-capacity" \
  COMFYART_CARTON_ORIGINALS="$archive/qa/1106-real-packaging-58d82ac9" COMFYART_TYPE_ROOT="$type_proof" COMFYART_MCO_TYPE_ROOT="$mcot_proof" \
  /workspace/.comfyart-test/bin/python -B -m pytest -c "$repo/pyproject.toml" -q -p conftest -p no:cacheprovider --tb=short \
    --confcutdir="$repo" --basetemp="$work/pytest" --junitxml="$out/test.junit.xml" "$root/test_original_signage.py" \
  2>&1 | tee "$out/test.log"
) || status=$?
printf '%s\n' "$status" > "$durable/exit.txt"
cp "$out/"{test.log,test.junit.xml,pins.txt} "$durable"/
if [[ $status == 0 ]]; then cp "$out/"{*.png,*.json} "$durable"/; fi
exit "$status"
