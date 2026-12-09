#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
root=$(realpath -e "$1")
originals=$(realpath -e "$2")
out=$(realpath -m "$3")
tmp=$(mktemp -d /dev/shm/ybc.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
repo="$tmp/ComfyArt"
export GIT_NO_LAZY_FETCH=1
git init -q "$repo"
printf '%s\n' "$(git -C "$root" rev-parse --path-format=absolute --git-path objects)" > "$repo/.git/objects/info/alternates"
git -C "$repo" config core.sparseCheckout true
git -C "$repo" config core.sparseCheckoutCone false
cp "$(git -C "$root" rev-parse --path-format=absolute --git-path info/sparse-checkout)" "$repo/.git/info/sparse-checkout"
git -C "$repo" update-ref --no-deref HEAD e5e048f5a00d1706808d911a8cd6ef5919e13156 2>"$out.snapshot-git.warn"
git -C "$repo" read-tree -mu HEAD 2>>"$out.snapshot-git.warn"
git -C "$repo" rev-parse HEAD 'HEAD^{tree}' HEAD:dist 2>>"$out.snapshot-git.warn"
export YEBAI_TEST_PYTHON="${YEBAI_TEST_PYTHON:-/workspace/.comfyart-test/bin/python}"
export YEBAI_TEST_PYTHONPATH="${YEBAI_TEST_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}"
bash "$here/run.sh" "$here/replay-base" "$repo" "$originals" "$here/quote" "$out" 2>"$out.git.warn"
