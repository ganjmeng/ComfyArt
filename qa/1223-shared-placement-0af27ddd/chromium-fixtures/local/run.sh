#!/usr/bin/env bash
set -euo pipefail
export GIT_NO_LAZY_FETCH=1
here=$(cd "$(dirname "$0")" && pwd)
out="${META_OUT:-$here/../publish}"
mkdir -p "$out"
runner=$here
repo=${META_REPO:-/workspace/ComfyArt}
head=${META_HEAD:-61fbbe9e43a3153a310073760d61d2ce749c11c8}
tmp=$(mktemp -d /dev/shm/m23.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -p "$tmp/ComfyArt" "$tmp/home"
cd "$tmp/ComfyArt"
git -C "$repo" archive "$head" __init__.py nodes.py api bot dist timeline src tests public pyproject.toml package.json package-lock.json index.html tsconfig.json vite.config.ts | tar -xmf -
cp "$here/"test_meta{_phase_native,_mixed_answer_native}.py tests/
cc -shared -fPIC -O2 "$runner/loopback.c" -o "$tmp/loopback.so" -ldl
git -C "$repo" rev-parse "$head" "$head^{tree}" "$head:dist" > "$out/product.pins"
suite=()
if [[ "${META_UNIT_ONLY:-0}" != 1 ]]; then suite+=(tests/test_meta_phase_native.py); fi
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$tmp/loopback.so" POSTER_CHROMIUM=/usr/bin/chromium META_EVIDENCE="$out" META_HEAD="$head" META_ASPECT_PRICE="${META_ASPECT_PRICE:-0}" META_EXPECT_PROVIDER_REPRICE="${META_EXPECT_PROVIDER_REPRICE:-0}" META_EXPECT_DEFERRED="${META_EXPECT_DEFERRED:-0}" META_EXPECT_PREVIOUS_DRAFT="${META_EXPECT_PREVIOUS_DRAFT:-0}" META_EXPECT_SCOPE_GUARD="${META_EXPECT_SCOPE_GUARD:-0}" META_EXPECT_BOUND_LEAK="${META_EXPECT_BOUND_LEAK:-0}" META_ORIGINAL="${META_ORIGINAL:-0}" META_ASSETS="${META_ASSETS:-/workspace/scratch/comfyart-911-20261208-mobile-hold/fixture-archive}" META_ANCHOR="${META_ANCHOR:-/workspace/scratch/comfyart-1058-lovart-anchor-recovery/0PGh26UHyYI15K7l.png}" PYTHONPATH="$tmp/ComfyArt:$tmp:$tmp/ComfyArt/tests:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" /workspace/.comfyart-test/bin/python -B "$runner/playwright-replay.py" -c pyproject.toml -q -p no:cacheprovider --basetemp="$tmp/probe" --tb=short --color=no --junitxml="$out/native.xml" "${suite[@]}" "$@" 2>&1 | tee "$out/native.log"
