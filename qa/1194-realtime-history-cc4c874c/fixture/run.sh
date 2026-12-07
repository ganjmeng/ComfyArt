#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
baseline=$(realpath "${RECOVERY46_BASELINE:?Set RECOVERY46_BASELINE to the published #46 fixture directory}")
supplement=$(realpath "${RECOVERY46_SUPPLEMENT:?Set the reference path to the sealed #1194 fixture directory}")
checkout=$(realpath "${1:?ComfyArt checkout}")
pin=$(realpath "${2:?Pin JSON with head, tree and dist}")
archive=$(realpath "${3:?Lovart photo-split-poster archive directory}")
shared=$(realpath "${4:?Shared loopback fixture directory}")
out=$(realpath -m "${5:?Fresh output directory}")
selection=${6:-live_second_tab_history}
python=${REPLAY_PYTHON:-python3}
chromium=${REPLAY_CHROMIUM:-$(command -v chromium)}
extra=${REPLAY_PYTHONPATH:-}
cd "$checkout"
[[ ! -e "$out" && -z $(git status --porcelain) ]]
mkdir -m 700 "$out"
tmp=$(mktemp -d /tmp/comfyart-46.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC -o "$tmp/loopback.so" "$shared/loopback.c" -ldl
env -i HOME="$tmp/home" PATH="$PATH" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
    PACKAGING_QA_OUT="$out" PHOTO_SPLIT_ARCHIVE="$archive" PHOTO_SPLIT_PIN="$(cat "$pin")" PHOTO_SPLIT_CHROMIUM="$chromium" \
    PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$here:$supplement:$baseline:$shared${extra:+:$extra}" \
    GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
    "$python" -m pytest -c "$checkout/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short -k "$selection" \
    --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" "$here/second_tab_recovery.py" 2>&1 | tee "$out/browser.log"
[[ -z $(git status --porcelain) ]]
