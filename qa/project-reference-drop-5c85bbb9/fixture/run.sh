#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${REFERENCE_PANEL_CHECKOUT:-$PWD}")
out=$(realpath -m "${1:?Provide a fresh output directory}")
drop=$(realpath -e "${DROP_REFERENCE_ARCHIVE:?Provide the original person and garment image directory}")
archive=$(realpath -e "${REFERENCE_PANEL_ARCHIVE:?Provide the frozen #41 archive directory}")
baseline=$(realpath -e "${REFERENCE_PANEL_BASELINE:?Provide existing #41 replay.py directory}")
panel_fixture=$(realpath -e "${REFERENCE_PANEL_FIXTURE:?Provide the exact candidate reference_panel_replay.py directory}")
shared=$(realpath -e "${REFERENCE_PANEL_LOOPBACK:?Provide existing #30 loopback fixture directory}")
python_bin=$(command -v "${REFERENCE_PANEL_PYTHON:-python3}")
extra=${REFERENCE_PANEL_PYTHONPATH:-}
cd "$checkout"
[[ ! -e "$out" && -z $(git status --porcelain) ]]
case "$out/" in "$checkout/"*) exit 2;; esac
mkdir -m 700 "$out"
tmp=$(mktemp -d "${REFERENCE_PANEL_TMP_ROOT:-/tmp}/comfyart-reference-isolation.XXXXXX")
trap 'rm -r -- "$tmp"; rm -f -- "$out/loopback.so"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$out/loopback.so" \
    PACKAGING_QA_OUT="$out" CRAYON_ARCHIVE="$archive" REFERENCE_PANEL_PIN="$here/pins.json" DROP_REFERENCE_ARCHIVE="$drop" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$shared:$baseline:$panel_fixture${extra:+:$extra}" \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/drop_reference_replay.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
