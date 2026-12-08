#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd)
mode="$1"
rev="$2"
shift 2
stage=$(mktemp -d /dev/shm/ca-ext-quote-fixture.XXXXXX)
trap 'rm -r -- "$stage"' EXIT
mkdir "$stage/ComfyArt" "$stage/home"
export GIT_NO_LAZY_FETCH=1
git -C "${QUOTE_FIXTURE_SOURCE:-$root/source}" archive "$rev" __init__.py nodes.py api bot src tests timeline public scripts package.json pyproject.toml | tar -x -C "$stage/ComfyArt"
cd "$stage/ComfyArt"
cc -shared -fPIC -O2 "$root/loopback.c" -o "$stage/loopback.so" -ldl
env -i PATH="$PATH" HOME="$stage/home" TMPDIR="$stage" LANG=C.UTF-8 GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$stage/loopback.so" \
    PYTHONPATH="${COMFYART_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
    "${COMFYART_QA_PYTHON:-/workspace/.comfyart-test/bin/python}" -B -m pytest -q -p no:cacheprovider --tb=short --color=no \
    --basetemp="$stage/pytest" --junitxml="${QUOTE_FIXTURE_OUT:-$root}/$mode.xml" "$@"
