#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass the exact ComfyArt checkout.}"
output="$(realpath -m "${2:?Pass a fresh output directory.}")"
for mode in staged wrong-size unstaged; do
  "$bundle/replay.sh" "$checkout" cc678f3de0914c2ca79d6e2cc66ad368f979a72f \
    536a5a484d060d92058db8cc780a82dfac7aac9d a64edaa36018cba320c26d7f124f320f32354ef5 "$output/$mode" "$mode"
done
