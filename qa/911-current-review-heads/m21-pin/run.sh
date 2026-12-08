#!/usr/bin/env bash
set -euo pipefail

[[ $# == 2 ]] || { printf 'Usage: bash run.sh SOURCE_GIT_REPO NEW_OUTPUT_DIR\n' >&2; exit 2; }
repo=$(realpath -e "$1")
out=$(realpath -m "$2")
base=96f4db4aaef380229a08b23be729048365fa6491
integrated=be44c45a91eb30872a75a024288c1dfc70101c4c
fixture=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d /dev/shm/m21-formal-pin.XXXXXX)
preload_dir=$(mktemp -d /tmp/m21-formal-pin.XXXXXX)
trap 'rm -r -- "$tmp" "$preload_dir"' EXIT
mkdir -m 700 "$tmp/home" "$tmp/ComfyArt" "$out"
export GIT_NO_LAZY_FETCH=1

git -C "$repo" archive "$base" __init__.py nodes.py api bot src tests timeline pyproject.toml package.json | tar -xf - -C "$tmp/ComfyArt"
git -C "$repo" diff "$integrated^" "$integrated" -- tests/test_portrait_studio_flow.py > "$out/portrait-pin.patch"
cc -shared -fPIC -O2 "$fixture/loopback.c" -o "$preload_dir/loopback.so" -ldl

python=${M21_PYTHON:-$(command -v python3)}
extra=${M21_PYTHONPATH:-}
cd "$tmp/ComfyArt"
run_tests() {
  env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 LD_PRELOAD="$preload_dir/loopback.so" \
    COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$tmp:$tmp/ComfyArt:$tmp/ComfyArt/tests${extra:+:$extra}" \
    "$python" -B -m pytest -q --tb=short -p no:cacheprovider "$@"
}
pin_test='tests/test_portrait_studio_flow.py::test_pins_sizes_and_model_tables_match_pinned_sha256[api/wavespeed_models.json]'
set +e
run_tests --junitxml="$out/red.xml" "$pin_test" 2>&1 | tee "$out/red.log"
status=${PIPESTATUS[0]}
set -e
test "$status" = 1
rg -q 'FAILED.*test_pins_sizes_and_model_tables_match_pinned_sha256' "$out/red.log"

git apply --check "$out/portrait-pin.patch"
git apply "$out/portrait-pin.patch"
run_tests --junitxml="$out/green.xml" tests/test_portrait_studio_flow.py tests/test_product_packaging_flow.py \
  tests/test_reference_video_1098.py tests/test_anim_2d_911.py 2>&1 | tee "$out/green.log"

index="$tmp/pin.index"
export GIT_INDEX_FILE="$index"
git -C "$repo" read-tree "$base"
path=tests/test_portrait_studio_flow.py
blob=$(git -C "$repo" hash-object -w "$tmp/ComfyArt/$path")
git -C "$repo" update-index --cacheinfo "100644,$blob,$path"
tree=$(git -C "$repo" write-tree)
head=$(git -C "$repo" commit-tree "$tree" -p "$base" -m 'test: pin the qualified M21 WaveSpeed price catalog')
test "$(git -C "$repo" rev-parse "$base:dist")" = "$(git -C "$repo" rev-parse "$head:dist")"
test "$(git -C "$repo" diff --name-only "$base" "$head")" = "$path"
git -C "$repo" diff --check "$base" "$head"
git -C "$repo" rev-parse "$head" "$head^{tree}" "$head:dist" > "$out/candidate.pins"
sha256sum api/wavespeed_models.json | cut -d ' ' -f1 > "$out/provider-price-catalog.sha256"
