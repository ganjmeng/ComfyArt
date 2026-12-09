#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# -eq 5 ]] || { echo 'Usage: replay.sh EXACT_GIT RIGHT_PAID_DIRECTION_BOARD.png VIEWPORT_GRID_DIR GOLD_54AF.png NEW_OUTPUT' >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(mktemp -d /dev/shm/linkedin-role-cold-input.XXXXXX)
trap 'rm -r -- "$root"' EXIT
export LINKEDIN_ARCHIVE="$root"
export LINKEDIN_GRID LINKEDIN_GOLD
LINKEDIN_GRID=$(realpath -e "$3")
LINKEDIN_GOLD=$(realpath -e "$4")
c_path="$root/qa/1118-alex-chen-native-eaab099c/paid"
mkdir -p "$c_path"
ln -s "$(realpath -e "$2")" "$c_path/supplier-original.png"
bash "$here/run-exact.sh" "$1" 6fd4c3dd328242ab28ec387721c5d4cd44c65f39 "$5"
