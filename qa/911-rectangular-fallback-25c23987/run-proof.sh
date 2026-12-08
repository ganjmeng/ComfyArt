#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# -ge 3 ]]
root=$(cd "$(dirname "$0")" && pwd -P)
source=$(realpath -e "$1")
revision="$2"
out=$(realpath -m "$3")
shift 3
run_dir=$(mktemp -d /dev/shm/mask-proof-run.XXXXXX)
trap 'rm -r -- "$run_dir"' EXIT
status=0
bash "$root/run-exact.sh" "$source" "$revision" "$run_dir/browser" "$@" || status=$?
mkdir -m 700 "$out"
python="${MASK_QA_PYTHON:-/workspace/.comfyart-test/bin/python}"
"$python" -B "$root/fixture/prepare_proof.py" "$run_dir/browser" "$out"
printf 'Chromium replay command exit %s\n' "$status"
exit "$status"
