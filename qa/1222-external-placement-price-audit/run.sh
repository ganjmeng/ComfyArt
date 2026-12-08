#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd)
source=/workspace/scratch/comfyart-911-fallback-continue-guard/source
sha=23d61abe038f981da2486fa30ced81802ceaa30b
tmp=$(mktemp -d /dev/shm/ca-external-price.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -p "$tmp/ComfyArt" "$tmp/home"
export GIT_NO_LAZY_FETCH=1
export GIT_ALTERNATE_OBJECT_DIRECTORIES=$(python3 - "$source/objects" <<'PY'
import sys
from pathlib import Path
paths, seen = [], set()
def add(path):
    if path in seen:
        return
    seen.add(path)
    paths.append(path)
    alt = path / 'info/alternates'
    if alt.exists():
        for candidate in alt.read_text().splitlines():
            add((path / candidate).resolve())
add(Path(sys.argv[1]))
print(':'.join(map(str, paths)))
PY
)
git --git-dir="$source" archive "$sha" __init__.py nodes.py api bot src timeline tests public scripts package.json pyproject.toml | tar -xf - -C "$tmp/ComfyArt"
cp "$root/test_price_boundary.py" "$tmp/ComfyArt/tests/"
cd "$tmp/ComfyArt"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" LANG=C.UTF-8 GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
    COMFYART_SKIP_NODE_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
    /workspace/.comfyart-test/bin/python -B -m pytest -q -p no:cacheprovider --tb=short --color=no -s \
    --basetemp="$tmp/probe" tests/test_price_boundary.py
