#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
[[ $# -ge 4 ]] || { echo 'Usage: replay.sh EXACT_REPOSITORY COMMIT ANCHOR_B.png EMPTY_OUTPUT_DIRECTORY' >&2; exit 2; }
repo=$(realpath -e "$1")
anchor=$(realpath -e "$3")
export YEB_PINNED_HEAD
YEB_PINNED_HEAD=$(git -C "$repo" rev-parse "$2")
export YEB_ANCHOR="$anchor"
export YEB_BRIEF="$(realpath -e "${YEB_BRIEF:-$root/frozen-brief.json}")"
shift 3
exec bash "$root/run-exact.sh" "$repo" "$YEB_PINNED_HEAD" "$@"
