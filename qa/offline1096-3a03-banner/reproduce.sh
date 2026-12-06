#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass the exact ComfyArt checkout.}"
output="$(realpath -m "${2:?Pass a fresh output directory.}")"
for mode in frozen final final-conflict same-item; do
  "$bundle/replay.sh" "$checkout" 3a03eb76bf77f079939c1813f14947576d9a0689 \
    6f16bfa2d29c838c8f91f07ca611cbc2cd8a162b beca1a027a80cf6b81d67917345eb996fc0692bc "$output/$mode" "$mode"
done
