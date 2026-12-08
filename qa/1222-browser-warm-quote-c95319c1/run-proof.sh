#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# -ge 3 ]]
root=$(cd "$(dirname "$0")" && pwd -P)
source=$(realpath -e "$1")
revision="$2"
out=$(realpath -m "$3")
shift 3
tmp=$(mktemp -d /dev/shm/manual-requote-proof.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
status=0
bash "$root/run-exact.sh" "$source" "$revision" "$tmp/browser" "$@" || status=$?
mkdir -m 700 "$out"
for artifact in "$tmp/browser/"*.jpg "$tmp/browser/"*.json "$tmp/browser/"*.xml "$tmp/browser/browser.log"; do
  if [[ -f "$artifact" ]]; then cp "$artifact" "$out/"; fi
done
for scenario in rise-cancel stable lower; do
  if [[ -d "$tmp/browser/$scenario" ]]; then cp -r "$tmp/browser/$scenario" "$out/"; fi
done
printf 'Chromium replay command exit %s\n' "$status"
exit "$status"
