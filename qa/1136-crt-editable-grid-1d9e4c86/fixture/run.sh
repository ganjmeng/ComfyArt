#!/usr/bin/env bash
set -euo pipefail
umask 077
fixture=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${1:?Provide the clean ComfyArt checkout}")
asset=$(realpath -e "${2:?Provide the fitted original PNG}")
output=$(realpath -m "${3:?Provide a new evidence directory}")
loopback=$(realpath -e "${CRT_LOOPBACK:?Provide the archived loopback C fixture}")
python=$(command -v "${CRT_PYTHON:-python3}")
extra=${CRT_EXTRA_PYTHONPATH:-}
test ! -e "$output"
cd "$checkout"
test -z "$(git status --porcelain)"
mkdir -p "$output"
scratch=$(mktemp -d /tmp/comfyart-grid-replay.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
mkdir -p "$scratch/home"
cc -shared -fPIC "$loopback" -o "$scratch/loopback.so" -ldl
env -i HOME="$scratch/home" PATH="$PATH" LANG=C.UTF-8 TMPDIR="$scratch" \
  GATE=1 LD_PRELOAD="$scratch/loopback.so" GRID_BASE="$asset" GRID_OUT="$output" GRID_SPEC="$fixture/GRID.json" \
  PYTHONPATH="$checkout:$checkout/..:$checkout/tests${extra:+:$extra}" GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  COMFYART_SKIP_NODE_TESTS=1 "$python" -m pytest -c "$checkout/pyproject.toml" -p conftest -p no:cacheprovider \
  -q --tb=short --basetemp="$scratch/pytest" --junitxml="$output/browser.xml" "$fixture/test_editable_grid.py" \
  2>&1 | tee "$output/browser.log"
