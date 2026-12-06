#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
shared=$(realpath "$here/../../product-packaging-native-befc01b/fixture")
repo=$(realpath "${1:?ComfyArt checkout}")
pin=$(realpath "${2:?JSON file containing head, tree and dist hashes}")
archive=$(realpath "${3:?Frozen #1130 QA directory}")
out=$(realpath -m "${4:?Fresh output directory}")
mode=${5:-budget}
python=${INTERIOR_PYTHON:-python3}
chromium=${INTERIOR_CHROMIUM:-$(command -v chromium)}
extra=${INTERIOR_PYTHONPATH:-}
[[ $mode == budget || $mode == legacy ]]
[[ ! -e $out && -f $pin && -d $archive ]]
cd "$repo"
[[ -z $(git status --porcelain) ]]
mkdir -p "$out/home"
cc -Wall -Wextra -shared -fPIC -o "$out/loopback.so" "$shared/loopback.c" -ldl
module=tests/test_local_restaurant_frozen_40.py
ln -s "$here/replay.py" "$module"
trap 'unlink "$module"' EXIT
env -i HOME="$out/home" PATH="$PATH" GATE=1 LD_PRELOAD="$out/loopback.so" \
    PACKAGING_QA_OUT="$out" INTERIOR_ARCHIVE="$archive" INTERIOR_REPLAY_PIN="$(cat "$pin")" \
    INTERIOR_REPLAY_MODE="$mode" INTERIOR_REPLAY_CHROMIUM="$chromium" \
    PYTHONPATH="$repo:$(dirname "$repo"):$shared${extra:+:$extra}" PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python" -m pytest -q -p no:cacheprovider --tb=short --basetemp="$out/pytest" \
    --junitxml="$out/browser.xml" "$module" 2>&1 | tee "$out/browser.log"
