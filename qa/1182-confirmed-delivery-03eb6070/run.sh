#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 || ! "$2" =~ ^[0-9a-f]{40}$ ]]; then
    printf 'Usage: bash %s <clean-ComfyArt-checkout> <exact-commit-sha> <new-output-directory>\n' "$0" >&2
    exit 2
fi

case_dir=$(cd "$(dirname "$0")" && pwd)
checkout=$(realpath "$1")
candidate=$2
output=$(realpath -m "$3")
pytest_bin=${COMFYART_QA_PYTEST:-/workspace/.comfyart-test/bin/pytest}
if [[ "$(git -C "$checkout" rev-parse HEAD)" != "$candidate" || -n "$(git -C "$checkout" status --porcelain)" ]]; then
    printf 'Candidate checkout must be clean at the requested commit.\n' >&2
    exit 2
fi
if [[ -e "$output" ]]; then
    printf 'Provide a new output directory.\n' >&2
    exit 2
fi

(cd "$case_dir" && sha256sum --check --strict SHA256SUMS)
mkdir -p "$output"
git -C "$checkout" rev-parse HEAD 'HEAD^{tree}' HEAD:dist | python3 -c '
import json
import sys

keys = ("head", "tree", "dist")
json.dump(dict(zip(keys, sys.stdin.read().splitlines(), strict=True)), sys.stdout, indent=2)
print()
' > "$output/pins.json"
cc -Wall -Wextra -shared -fPIC -o "$output/loopback.so" "$case_dir/fixture/loopback.c" -ldl

cd "$checkout"
overall=0
for variant in complete missing; do
    status=0
    PACKAGING_QA_OUT="$output/$variant" \
    PACKAGING_QA_ARCHIVE_DIR="$case_dir/inputs" \
    PACKAGING_QA_PINS="$output/pins.json" \
    PACKAGING_QA_LOOPBACK_PRELOAD="$output/loopback.so" \
    PACKAGING_QA_PYTEST="$pytest_bin" \
    bash "$case_dir/fixture/run.sh" "$variant" || status=$?
    printf '%s\t%s\n' "$variant" "$status" >> "$output/results.tsv"
    if (( status != 0 )); then
        overall=1
    fi
done
exit "$overall"
