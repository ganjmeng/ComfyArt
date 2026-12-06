#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass the exact ComfyArt checkout.}"
source="${2:?Pass the frozen M21.mp4.}"
output="$(realpath -m "${3:?Pass a fresh output directory.}")"
mode="${4:-greens}"
case "$mode" in
  greens) modes=(missing answer-only quote) ;;
  missing|answer-only|quote|mock-continue) modes=("$mode") ;;
  *) exit 2 ;;
esac
for item in "${modes[@]}"; do
  "$bundle/replay.sh" "$checkout" a233ce675972d37cef605df1c98c8e246166491d \
    2e773aa49f0930e1fd838360ad1ac9c2dc0d371b 4264ddcbe845a8ced443cac7be7216196e0a7036 "$output/$item" "$source" "$item"
done
