#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass the exact checkout.}"
output="${2:?Pass a new output directory.}"
mode="${3:-chromium}"
case "$mode" in chromium|http) ;; *) exit 2 ;; esac
exec "$here/$mode-harness/replay.sh" "$checkout" 04ce5e378c292b83d89046fe6e116a6cc8c29f0d ab9210688e5b7936803983d5a1495543e4b16386 e3b98d45348a7b7222b320075bc2f4287c257f87 "$output"
