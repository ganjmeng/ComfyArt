#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(realpath -e "$1")
out=$(realpath -m "$2")
tmp=$(mktemp -d /dev/shm/ybh.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
repo="$tmp/ComfyArt"
export GIT_NO_LAZY_FETCH=1
git init -q "$repo"
printf '%s\n' "$(git -C "$root" rev-parse --path-format=absolute --git-path objects)" > "$repo/.git/objects/info/alternates"
git -C "$repo" config core.sparseCheckout true
git -C "$repo" config core.sparseCheckoutCone false
printf '%s\n' '/*' '!/*/' '/api/' '/bot/' '/src/' '/dist/' '/tests/' '/public/' '/scripts/' '/timeline/' > "$repo/.git/info/sparse-checkout"
git -C "$repo" update-ref --no-deref HEAD e5e048f5a00d1706808d911a8cd6ef5919e13156
git -C "$repo" read-tree -mu HEAD
export REVIEW_BOARD_DIR="${REVIEW_BOARD_DIR:?Path to the three archived ComfyArt PNGs}"
export REVIEW_LOVART_B="${REVIEW_LOVART_B:?Path to the archived Lovart B PNG}"
bash "$here/run.sh" "$out" "$repo"
