#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd -P)
audit=/workspace/scratch/comfyart-1223-local-placement-authority-audit
repo=${HANDOFF_RACE_REPO:-$audit/external-compat/browser-candidate}
revision=${HANDOFF_RACE_REV:-0af27ddd9a7f0f7c6eadaa33a79cb7706d62490c}
out=${HANDOFF_RACE_OUT:-$root/exact}
mkdir -p "$out"
tmp=$(mktemp -d /dev/shm/ca-placement-handoff.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir "$tmp/ComfyArt" "$tmp/home"
export GIT_NO_LAZY_FETCH=1
git -C "$repo" rev-parse "$revision" "$revision^{tree}" "$revision:dist" > "$out/pins" 2>"$tmp/git.log"
git -C "$repo" archive "$revision" __init__.py nodes.py api bot src tests timeline public scripts package.json pyproject.toml 2>>"$tmp/git.log" | tar -x -C "$tmp/ComfyArt"
cp "$root/test_local_handoff_race.py" "$tmp/ComfyArt/tests/"
cc -shared -fPIC -O2 "$root/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$tmp/ComfyArt"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$tmp/loopback.so" \
    HANDOFF_RACE_PIN="$(paste -sd, "$out/pins")" HANDOFF_RACE_OUT="$out" \
    PYTHONPATH="$tmp:$tmp/ComfyArt/tests:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
    /workspace/.comfyart-test/bin/python -B -m pytest -q -p no:cacheprovider --tb=short --color=no \
    --basetemp="$tmp/probe" --junitxml="$out/results.xml" tests/test_local_handoff_race.py "$@" 2>&1 | tee "$out/results.log"
