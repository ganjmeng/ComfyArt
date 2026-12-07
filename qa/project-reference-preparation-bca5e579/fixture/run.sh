#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath -e "${REFERENCE_PANEL_CHECKOUT:-$PWD}")
out=$(realpath -m "${1:?Provide a fresh output directory}")
archive=$(realpath -e "${REFERENCE_PANEL_ARCHIVE:?Provide the frozen #41 archive directory}")
baseline=$(realpath -e "${REFERENCE_PANEL_BASELINE:?Provide existing #41 replay.py directory}")
shared=$(realpath -e "${REFERENCE_PANEL_LOOPBACK:?Provide existing #30 loopback fixture directory}")
pin=$(realpath -e "${REFERENCE_PANEL_PIN:?Provide exact HEAD/tree/dist pin}")
python_bin=$(command -v "${REFERENCE_PANEL_PYTHON:-python3}")
extra=${REFERENCE_PANEL_PYTHONPATH:-}
selector=${2:-reference_shelf}
cd "$checkout"
[[ ! -e "$out" && -z $(git status --porcelain) ]]
case "$out/" in "$checkout/"*) exit 2;; esac
mkdir -m 700 "$out"
tmp=$(mktemp -d "${REFERENCE_PANEL_TMP_ROOT:-/tmp}/comfyart-reference-panel.XXXXXX")
trap 'rm -r -- "$tmp"; rm -f -- "$out/loopback.so"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$out/loopback.so" \
    PACKAGING_QA_OUT="$out" CRAYON_ARCHIVE="$archive" REFERENCE_PANEL_PIN="$pin" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$shared:$baseline${extra:+:$extra}" \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python_bin" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short -k "$selector" \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/reference_panel_replay.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
