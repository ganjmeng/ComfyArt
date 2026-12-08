#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# == 5 ]] || { printf '%s\n' 'Usage: replay.sh COMFYART_CHECKOUT M21_MP4 ARCHIVED_RESULT_MP4 CONTROLS_DIR NEW_OUTPUT_DIR' >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "$1")
source=$(realpath -e "$2")
archive=$(realpath -e "$3")
controls=$(realpath -e "$4")
out=$(realpath -m "$5")
python=${POSTER_PYTHON:-$(command -v python3)}
chromium=${POSTER_CHROMIUM:-$(command -v chromium || command -v chromium-browser)}
extra=${POSTER_EXTRA_PYTHONPATH:-}
[[ -x "$python" && -x "$chromium" && -f "$repo/dist/index.html" && ! -e "$out" ]]
case "$out/" in "$repo/"*) printf '%s\n' 'Use an evidence directory outside the checkout.' >&2; exit 2 ;; esac
cd "$repo"
export GIT_NO_LAZY_FETCH=1
git diff --quiet --no-ext-diff
git diff --cached --quiet --no-ext-diff
"$python" -E -B - "$here/CASE.json" "$source" "$archive" <<'PY'
import hashlib
import json
from pathlib import Path
import subprocess
import sys

case = json.loads(Path(sys.argv[1]).read_text())
head, tree, dist = subprocess.check_output(['git', 'rev-parse', 'HEAD', 'HEAD^{tree}', 'HEAD:dist'], text=True).splitlines()
assert case['candidate_trees'].get(head) == tree and case['dist_tree'] == dist, 'Unexpected checkout or frontend tree'
paths = [Path(arg) for arg in sys.argv[2:]]
assert paths[0].name == case['source']['filename'], 'The source file must have its archived name M21.mp4'
for path, name in zip(paths, ('source', 'archived_result'), strict=True):
    expected = case[name]
    assert path.stat().st_size == expected['bytes'], f'Unexpected {name} file size'
    with path.open('rb') as file:
        assert hashlib.file_digest(file, 'sha256').hexdigest() == expected['sha256'], f'{name} hash mismatch'
PY
mkdir -p -m 700 "$out"
temp=$(mktemp -d /tmp/comfyart-m21-offline.XXXXXX)
trap 'rm -r -- "$temp"' EXIT
mkdir -m 700 "$temp/home"
cc -shared -fPIC -O2 "$here/loopback.c" -o "$temp/loopback.so" -ldl

env -i PATH="$PATH" HOME="$temp/home" TMPDIR="$temp" GATE=1 LD_PRELOAD="$temp/loopback.so" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here${extra:+:$extra}" \
  PYTHONDONTWRITEBYTECODE=1 GIT_NO_LAZY_FETCH=1 COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 \
  POSTER_CHROMIUM="$chromium" REPLAY_SOURCE="$source" REPLAY_ORIGINAL="$archive" REPLAY_CONTROLS="$controls" REPLAY_OUT="$out" \
  "$python" -B "$here/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -p no:cacheprovider \
  --basetemp="$temp/pytest" -q --tb=short --junitxml="$out/browser.xml" \
  "$here/test_delivery_receipts.py" "$here/test_archived_video.py" 2>&1 | tee "$out/browser.log"
