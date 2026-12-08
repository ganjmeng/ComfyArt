#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd)
source=${PLACEMENT_AUDIT_SOURCE:-/workspace/scratch/comfyart-1223-placement-only/source}
sha=${PLACEMENT_AUDIT_HEAD:-b9cce65e605a0b3cd7f5713fdb0a620db4639a17}
out=${PLACEMENT_AUDIT_OUT:-$root/exact}
mkdir -p "$out"
tmp=$(mktemp -d /dev/shm/ca-placement-audit.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -p "$tmp/ComfyArt" "$tmp/home"
export GIT_NO_LAZY_FETCH=1
git --git-dir="$source" rev-parse "$sha" "$sha^{tree}" "$sha:dist" > "$out/pins" 2> "$tmp/git.err"
git --git-dir="$source" archive "$sha" __init__.py nodes.py api bot src timeline tests public scripts package.json pyproject.toml 2>> "$tmp/git.err" | tar -xf - -C "$tmp/ComfyArt"
cp "$root/test_local_stage_authority.py" "$tmp/ComfyArt/tests/"
cc -shared -fPIC -O2 "$root/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$tmp/ComfyArt"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$tmp/loopback.so" \
    PLACEMENT_AUDIT_OUT="$out" PLACEMENT_AUDIT_EXPECT_DONE="${PLACEMENT_AUDIT_EXPECT_DONE:-0}" \
    PYTHONPATH="$tmp:$tmp/ComfyArt/tests:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
    /workspace/.comfyart-test/bin/python -B -m pytest -q -p no:cacheprovider --tb=short --color=no \
    --basetemp="$tmp/probe" --junitxml="$out/results.xml" tests/test_local_stage_authority.py "$@" 2>&1 | tee "$out/results.log"
