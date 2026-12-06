#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass the exact checkout.}"
output="${2:?Pass a new output directory.}"
mode="${3:-chromium}"
case "$mode" in chromium|http) ;; *) exit 2 ;; esac
exec "$here/$mode-harness/replay.sh" "$checkout" b01929f5f700dfbf4a9bd06e6fddd55fd734cebc 74d3484312f68a880e31d217e415792ef266e457 e3b98d45348a7b7222b320075bc2f4287c257f87 "$output"
