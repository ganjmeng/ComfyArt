#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass the exact ComfyArt checkout.}"
frozen_source="${2:?Pass the frozen source PNG.}"
output="$(realpath -m "${3:?Pass a fresh output directory.}")"
for mode in source missing ratio; do
  "$bundle/replay.sh" "$checkout" aeb91a6678623fcecfd8976daae32b6205482a8b \
    250e63c4d3efa25b0598ca2855afe4900bd4cf4e 18f2e3790ab501a9063e87b897fddda5fb7b6a28 \
    "$output/$mode" "$frozen_source" "$mode"
done
