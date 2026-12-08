#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# == 3 ]] || { printf '%s\n' 'Usage: run.sh EXACT_CHECKOUT M21_MP4 NEW_OUTPUT_DIR' >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "$1")
source=$(realpath -e "$2")
out=$(realpath -m "$3")
python=${POSTER_PYTHON:-$(command -v python3)}
extra=${POSTER_EXTRA_PYTHONPATH:-}
[[ ! -e "$out" ]]
case "$out/" in "$repo/"*) exit 2 ;; esac
export GIT_NO_LAZY_FETCH=1
cd "$repo"
[[ $(git rev-parse HEAD) == 04bfb86f4f0fe1c1bc99165ebdd3dabf50a78043 ]]
[[ $(git rev-parse 'HEAD^{tree}') == 37593f4aeedb3994ef87199058eb25279e888e49 ]]
git diff --quiet --no-ext-diff && git diff --cached --quiet --no-ext-diff
printf '%s  %s\n' cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb "$source" | sha256sum -c --status
mkdir -p "$out"
tmp=$(mktemp -d /tmp/ca1098-style-order.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir "$tmp/home"
cc -shared -fPIC "$here/loopback.c" -o "$tmp/loopback.so" -ldl
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
  LD_PRELOAD="$tmp/loopback.so" PYTHONDONTWRITEBYTECODE=1 M21_FROZEN_SOURCE="$source" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here${extra:+:$extra}" \
  "$python" -m pytest -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$tmp/pytest" --junitxml="$out/capability.xml" \
  "$here/test_style_anchor_capability.py" 2>&1 | tee "$out/capability.log"
