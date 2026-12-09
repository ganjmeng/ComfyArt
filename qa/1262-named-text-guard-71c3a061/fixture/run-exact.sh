#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
objects_repo=$(realpath -e "${1:?Local Git object source}")
pin=${2:?Pinned candidate Git SHA}
stage=${3:?baseline, intermediate or candidate}
out=$(realpath -m "${4:?New output directory}")
yebai=$(realpath -e "${YEBAI_ARCHIVED_PNG:?Pinned YeBai B native export}")
sona=$(realpath -e "${SONA_ARCHIVED_PNG:?Pinned SONA native export}")
photo=$(realpath -e "${SONA_SOURCE_PHOTO:?Original SONA paid anchor PNG}")
board=$(realpath -e "${SONA_SCENE_PROOF:?Archived editable SONA neutral project proof}")
[[ "$pin" =~ ^[0-9a-f]{40}$ && "$stage" =~ ^(baseline|intermediate|candidate)$ ]]
export GIT_NO_LAZY_FETCH=1
scratch=$(mktemp -d /dev/shm/capair.XXXXXX)
trap 'rm -r -- "$scratch"' EXIT
checkout="$scratch/ComfyArt"
git init --quiet "$checkout"
objects_dir=$(git -C "$objects_repo" rev-parse --path-format=absolute --git-path objects)
python3 - "$objects_dir" > "$checkout/.git/objects/info/alternates" <<'PY'
from collections import deque
from pathlib import Path
import sys

pending = deque([Path(sys.argv[1])])
seen = set()
while pending:
    objects = pending.popleft().resolve()
    if objects in seen or not objects.is_dir():
        continue
    seen.add(objects)
    print(objects)
    alternates = objects / 'info' / 'alternates'
    if alternates.is_file():
        pending.extend(objects / name for name in alternates.read_text().splitlines() if name)
PY
git -C "$checkout" config core.sparseCheckout true
git -C "$checkout" config core.sparseCheckoutCone false
printf '%s\n' '/*' '!/*/' '/api/' '/bot/' '/src/' '/dist/' '/tests/' '/scripts/' '/timeline/' > "$checkout/.git/info/sparse-checkout"
if ! { git -C "$checkout" update-ref --no-deref HEAD "$pin" && git -C "$checkout" read-tree -mu HEAD; } 2>"$scratch/git-materialization.log"; then
    tail -24 "$scratch/git-materialization.log" >&2
    exit 1
fi
mkdir -m 700 "$out" "$scratch/home"
cc -Wall -Wextra -shared -fPIC "$here/loopback.c" -o "$scratch/loopback.so" -ldl
cd "$checkout"
env -i HOME="$scratch/home" PATH="$PATH" TMPDIR="$scratch" LANG=C.UTF-8 LD_PRELOAD="$scratch/loopback.so" \
  PACKAGING_QA_OUT="$out" EXPORT_PAIR_STAGE="$stage" EXPORT_PAIR_PIN="$pin" REQUIRE_COUNTED_JPG="${REQUIRE_COUNTED_JPG:-0}" \
  YEBAI_ARCHIVED_PNG="$yebai" SONA_ARCHIVED_PNG="$sona" SONA_SOURCE_PHOTO="$photo" SONA_SCENE_PROOF="$board" \
  PYTHONPATH="$checkout:$checkout/..:$checkout/tests:$here:/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages" \
  COMFYART_SKIP_NODE_TESTS=1 COMFYART_SKIP_KEY_CHECK=1 COMFYART_LLM_MAX_ATTEMPTS=1 GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 \
  /workspace/.comfyart-test/bin/python -B -m pytest -c pyproject.toml -p conftest -q -p no:cacheprovider --tb=short \
  --basetemp="$scratch/pytest" --junitxml="$out/browser.xml" "$here/test_joint.py" 2>&1 | tee "$out/browser.log"
