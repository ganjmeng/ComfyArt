#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# == 5 ]] || { echo 'Usage: run.sh CHECKOUT NEW_OUTPUT_DIR LOVART_DIR FIRST_PAID_DIR EXPECTED_HEAD'; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
repo=$(realpath -e "$1")
out=$(realpath -m "$2")
left=$(realpath -e "$3")
first=$(realpath -e "$4")
expected="$5"
python_bin=$(command -v "${CLOTHING_QA_PYTHON:-python3}")
test ! -e "$out"
cd "$repo"
export GIT_NO_LAZY_FETCH=1
test -z "$(git status --porcelain)"
test "$(git rev-parse HEAD)" = "$expected"
pins=$("$python_bin" -c 'import json, subprocess; print(json.dumps(dict(zip(("head","tree","dist"),subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines(),strict=True))))')
mkdir -p "$out"
temporary=$(mktemp -d /tmp/comfyart-clothing-portrait.XXXXXX)
trap 'rm -r -- "$temporary"' EXIT
mkdir -p "$temporary/home"
cc -shared -fPIC "$here/loopback.c" -o "$temporary/loopback.so" -ldl
env -i PATH="$PATH" HOME="$temporary/home" TMPDIR="$temporary" LANG=C.UTF-8 GATE=1 COMFYART_SKIP_NODE_TESTS=1 \
  COMFYART_SKIP_KEY_CHECK=1 LD_PRELOAD="$temporary/loopback.so" \
  PYTHONPATH="$repo:$repo/..:$repo/tests${CLOTHING_QA_EXTRA_PYTHONPATH:+:$CLOTHING_QA_EXTRA_PYTHONPATH}" PYTHONDONTWRITEBYTECODE=1 \
  CLOTHING_QA_OUT="$out" CLOTHING_QA_LEFT="$left" CLOTHING_QA_FIRST_PAID="$first" CLOTHING_QA_PINS="$pins" \
  "$python_bin" -m pytest -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider -q --tb=short \
  --basetemp="$temporary/pytest" --junitxml="$out/browser.xml" "$here/test_native_portrait.py" 2>&1 | tee "$out/browser.log"
