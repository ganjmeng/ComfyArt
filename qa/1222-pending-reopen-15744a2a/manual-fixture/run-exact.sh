#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# -ge 3 ]]
root=$(cd "$(dirname "$0")" && pwd -P)
source=$(realpath -e "$1")
revision="$2"
out=$(realpath -m "$3")
shift 3
stage=$(mktemp -d /dev/shm/ref-fallback-independent.XXXXXX)
trap 'rm -r -- "$stage"' EXIT
repo="$stage/ComfyArt"
mkdir "$repo"
export GIT_NO_LAZY_FETCH=1
git -C "$source" archive "$revision" __init__.py nodes.py api bot dist timeline src tests public scripts pyproject.toml package.json | tar -x -C "$repo"
git -C "$repo" init -q
git -C "$source" rev-parse --path-format=absolute --git-path objects > "$repo/.git/objects/info/alternates"
git -C "$repo" update-ref HEAD "$revision"
git -C "$repo" rev-parse HEAD 'HEAD^{tree}' HEAD:dist
bash "$root/fixture/run.sh" "$repo" "$out" "$@"
