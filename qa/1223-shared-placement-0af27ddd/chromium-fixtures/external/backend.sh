#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "$1")
revision=$(git -C "$repo" rev-parse "$2")
out=$(realpath -m "$3")
shift 3
tmp=$(mktemp -d /dev/shm/ca-external-source.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -p "$tmp/ComfyArt" "$tmp/home"
export GIT_NO_LAZY_FETCH=1
git -C "$repo" archive "$revision" __init__.py nodes.py api bot src timeline tests public scripts package.json pyproject.toml | tar -xf - -C "$tmp/ComfyArt"
cp "$here/test_external_content_quote.py" "$tmp/ComfyArt/tests/"
cd "$tmp/ComfyArt"
cc -shared -fPIC -O2 "$here/manual-fixture/fixture/loopback.c" -o "$tmp/loopback.so" -ldl
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$tmp/loopback.so" \
    PYTHONPATH="${COMFYART_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
    "${COMFYART_QA_PYTHON:-/workspace/.comfyart-test/bin/python}" -B -m pytest -q -p no:cacheprovider --tb=short --color=no -s \
    --basetemp="$tmp/probe" --junitxml="$out" tests/test_external_content_quote.py "$@"
