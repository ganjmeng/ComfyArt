#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Clean candidate checkout}")
out=$(realpath -m "${2:?Fresh evidence directory}")
loopback=$(realpath -e "${BOARD_LOOPBACK_C:?Existing loopback.c}")
python_bin=$(command -v "${BOARD_QA_PYTHON:-python3}")
test ! -e "$out"
cd "$checkout"

pins=$("$python_bin" -c 'import json, subprocess; print(json.dumps(dict(zip(("head","tree","dist"),subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines(),strict=True))))')
mkdir -p "$out"
tmp=$(mktemp -d /tmp/comfyart-editable-directions.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -p "$tmp/home"
cc -shared -fPIC "$loopback" -o "$tmp/loopback.so" -ldl
env -i HOME="$tmp/home" PATH="$PATH" LANG=C.UTF-8 TMPDIR="$tmp"  GATE=1 LD_PRELOAD="$tmp/loopback.so" COMFYART_MARKETPLACE_REFERENCE_SHOTS="$out" COMFYART_EXPLICIT_REFERENCE_CANVAS_SHOTS="$out"  PYTHONPATH="$here:$checkout:$checkout/..:$checkout/tests:${BOARD_TEST_PYTHONPATH:-}"  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1  "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p chromium_here -p no:cacheprovider  -q --tb=short --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "${@:3}"  2>&1 | tee "$out/browser.log"
