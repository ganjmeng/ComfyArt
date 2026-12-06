#!/usr/bin/env bash
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
checkout="${1:?Pass the exact clean ComfyArt checkout.}"
source="${2:?Pass the frozen M21.mp4.}"
output="$(realpath -m "${3:?Pass a fresh output directory.}")"
expected_sha="${4:?Pass the full commit.}"
expected_tree="${5:?Pass the full source tree.}"
expected_dist="${6:?Pass the full dist tree.}"
shift 6
if (( $# == 0 )); then
  set -- missing answer-only quote mock-continue invalid-ref-quote missing-ref-quote changed-ref changed-audio cancel missing-both-controls missing-both-direct
fi
status=0
for mode in "$@"; do
  printf 'Running %s on %s\n' "$mode" "$expected_sha"
  if "$bundle/replay.sh" "$checkout" "$expected_sha" "$expected_tree" "$expected_dist" "$output/$mode" "$source" "$mode"; then
    printf 'Passed %s\n' "$mode"
  else
    printf 'Failed %s\n' "$mode" >&2
    status=1
  fi
done
exit "$status"
