#!/usr/bin/env bash
set -euo pipefail
umask 077
base=$(cd "$(dirname "$0")" && pwd -P)
[[ $# -eq 4 ]] || { echo 'Usage: run.sh EXACT_REPOSITORY REVISION ORIGINAL_1536.png OUTPUT_DIRECTORY' >&2; exit 2; }
repo=$(realpath -e "$1")
export YEB_PINNED_HEAD
YEB_PINNED_HEAD=$(git -C "$repo" rev-parse "$2")
export YEB_TITLE_INPUT
YEB_TITLE_INPUT=$(realpath -e "$3")
out=$(realpath -m "$4")
[[ ! -e "$out" ]]
exec bash "$base/run-exact.sh" "$repo" "$YEB_PINNED_HEAD" "$out"
