#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# -eq 6 ]] || { echo 'Usage: replay.sh EXACT_GIT REV ORIGINAL.png PUBLIC.zip PATCH.png OUTPUT' >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
export TITLE_REPLAY_ORIGINAL TITLE_REPLAY_PATCH TITLE_REPLAY_ZIP TITLE_REPLAY_FROZEN TITLE_REPLAY_PIN
TITLE_REPLAY_ORIGINAL=$(realpath -e "$3")
TITLE_REPLAY_ZIP=$(realpath -e "$4")
TITLE_REPLAY_PATCH=$(realpath -e "$5")
TITLE_REPLAY_FROZEN="$here/frozen-input.json"
TITLE_REPLAY_PIN=$(git -C "$1" rev-parse "$2")
exec bash "$here/run-exact.sh" "$1" "$TITLE_REPLAY_PIN" "$6"
