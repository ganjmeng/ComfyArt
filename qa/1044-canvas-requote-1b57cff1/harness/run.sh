#!/usr/bin/env bash
set -euo pipefail
umask 077
fixtures=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?candidate ComfyArt checkout}")
out=$(realpath -m "${2:?new output directory}")
python=${COMFYART_QA_PYTHON:-python3}
chromium=${COMFYART_QA_CHROMIUM:-/usr/bin/chromium}
extra=${COMFYART_QA_PYTHONPATH:-}
cd "$repo"
[[ ! -e "$out" && "$out/" != "$repo/"* ]]
[[ -z $(git status --porcelain) ]]
mkdir "$out"
git rev-parse HEAD 'HEAD^{tree}' HEAD:dist > "$out/pins.txt"
tmp=$(mktemp -d /tmp/ca-1044-reprice.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -p "$tmp/home-unit" "$tmp/home-browser"
cc -shared -fPIC "$fixtures/loopback.c" -o "$tmp/loopback.so" -ldl
env -i PATH="$PATH" HOME="$tmp/home-unit" TMPDIR="$tmp" LD_PRELOAD="$tmp/loopback.so" PYTHONDONTWRITEBYTECODE=1 \
  "$python" -m pytest -p no:cacheprovider -q --basetemp="$tmp/unit" --junitxml="$out/unit.xml" \
  tests/test_wavespeed.py tests/test_provider_admin.py tests/test_ui_credits_397.py tests/test_video_quote_tier.py
env -i PATH="$PATH" HOME="$tmp/home-browser" TMPDIR="$tmp" LANG=C.UTF-8 LD_PRELOAD="$tmp/loopback.so" \
  PYTHONDONTWRITEBYTECODE=1 GATE=1 COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 POSTER_CHROMIUM="$chromium" \
  PYTHONPATH="$repo/tests${extra:+:$extra}" "$python" -B "$fixtures/playwright-replay.py" -q -p no:cacheprovider \
  --basetemp="$out/browser" --junitxml="$out/browser.xml" tests/test_e2e_comment_edit.py -k canvas_cost_changes
