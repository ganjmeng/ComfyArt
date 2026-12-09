#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
temp=$(mktemp -d /dev/shm/comfyart-anchor.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$temp/loopback.so" -ldl
mkdir "$temp/home"
env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$temp/loopback.so" \
  PYTHONPATH="${COMFY_ANCHOR_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}" \
  "${COMFY_ANCHOR_PYTHON:-/workspace/.comfyart-test/bin/python}" "$here/test_anchor.py" "$@"
