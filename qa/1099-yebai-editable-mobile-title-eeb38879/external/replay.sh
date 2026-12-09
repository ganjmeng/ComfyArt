#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# -eq 4 ]] || { printf 'Usage: bash replay.sh EXACT_REPOSITORY REVISION ORIGINAL_1536.png OUTPUT_DIRECTORY\n' >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "$1")
original=$(realpath -e "$3")
output=$(realpath -m "$4")
tmp=$(mktemp -d /dev/shm/title-skill-input.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
cp "$here/input/layout.json" "$here/input/patch.png" "$tmp/"
cp "$original" "$tmp/source.png"
export TITLE_REPLAY_INPUT="$tmp"
bash "$here/run-exact.sh" "$repo" "$2" "$output"
