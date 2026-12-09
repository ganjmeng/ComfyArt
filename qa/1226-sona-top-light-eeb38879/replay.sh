#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# -eq 6 ]] || { echo 'Usage: replay.sh EXACT_GIT NEUTRAL_DIR PAID_PHOTO ACCEPTED_SHA_0F.png LOVART_OFFICIAL.png NEW_OUTPUT_DIR' >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
export SONA_BASELINE SONA_PAID SONA_BASE_A SONA_LOVART
SONA_BASELINE=$(realpath -e "$2")
SONA_PAID=$(realpath -e "$3")
SONA_BASE_A=$(realpath -e "$4")
SONA_LOVART=$(realpath -e "$5")
exec bash "$here/run-exact.sh" "$1" eeb3887955d1370b2a067c03f43f5b38f7113c69 "$6"
