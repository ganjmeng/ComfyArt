#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
base=$(realpath -e "${1:?Existing creator native replay fixture}")
repo=$(realpath -e "${2:?Exact ComfyArt checkout}")
originals=$(realpath -e "${3:?Directory with corrected paid PNGs}")
layout=$(realpath -e "${4:?Existing palette layout.json}")
out=$(realpath -m "${5:?Fresh evidence directory}")
transport=$(realpath -e "${YEBAI_QUOTE_FIXTURE:?Existing quote_transport fixture directory}")
previous=$(realpath -e "${YEBAI_EDITABLE_FIXTURE:?Existing editable palette fixture directory}")
mobile=$(realpath -e "${YEBAI_MOBILE_FIXTURE:?Existing native companion fixture directory}")
native=$(realpath -e "${YEBAI_NATIVE_FIXTURE:?Native mobile canvas fixture directory}")
raster=$(realpath -e "${YEBAI_RASTER_FIXTURE:?Existing PDF artifact probe fixture directory}")
python=${YEBAI_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}
test ! -e "$out"
test -z "$(git -C "$repo" status --porcelain)"
tmp=$(mktemp -d "${YEBAI_TEST_TEMP:-/tmp}/yje.XXXXXX")
trap 'rm -r -- "$tmp"' EXIT
mkdir "$out" "$tmp/home"
cc -shared -fPIC -O2 "$base/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
    LANG=C.UTF-8 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 POSTER_CHROMIUM=/usr/bin/chromium \
    YEBAI_ARTIFACTS="$out" YEBAI_PAID_ORIGINALS="$originals" YEBAI_SWATCH_LAYOUT="$layout" \
    YEBAI_EDITABLE_SEED="${YEBAI_EDITABLE_SEED:?Existing native project seed and verified receipt}" \
    RASTER_EDGE_OUT="$tmp" \
    PYTHONPATH="$repo/tests:$repo:$repo/..:$base:$transport:$previous:$mobile:$native:$raster${YEBAI_TEST_PYTHONPATH:+:$YEBAI_TEST_PYTHONPATH}" \
    "$python" "$base/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_joined_export.py" \
    2>&1 | tee "$out/browser.log"
