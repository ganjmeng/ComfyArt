#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
base=/workspace/scratch/comfyart-1092-kigu-after-one-shot
native=$(realpath -e "${KIGU_NATIVE_REPLAY_DIR:-/workspace/scratch/comfyart-1092-replay/publish-cc6}")
fence=$(realpath -e "${KIGU_ONE_IMAGE_FENCE_DIR:-/workspace/scratch/comfyart-1096-one-job-dry}")
quote_fence=$(realpath -e "${KIGU_QUOTE_FENCE_DIR:-/workspace/scratch/comfyart-1109-sona-official-quote}")
python=${KIGU_QA_PYTHON:-/workspace/.comfyart-test/bin/python}
chromium=${KIGU_QA_CHROMIUM:-/usr/bin/chromium}
extra_python=${KIGU_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
if [ "${1:?Seedream variant directory or --staged}" = --staged ]; then
  repo=$(realpath -e "${2:?Exact application checkout}")
  fixture=$(realpath -e "${3:?Isolated archived fixture directory}")
  out=$(realpath -m "${4:?Fresh replay output directory}")
  case "$out/" in "$repo/"*|"$fixture/"*) exit 2 ;; esac
  test ! -e "$out"
  GIT_NO_LAZY_FETCH=1 "$python" -B - "$repo" "$fixture" <<'PY'
import json
from pathlib import Path
import subprocess
import sys
repo, fixture = map(Path, sys.argv[1:])
pins = json.loads((fixture / "scenario.json").read_text())["pins"]
git = lambda *args: subprocess.check_output(["git", "-C", str(repo), *args], text=True)
assert not git("status", "--porcelain")
assert git("rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist").splitlines() == [pins[k] for k in ("head", "tree", "dist")]
PY
  mkdir -m 700 "$out"
else
  variant=$(realpath -e "$1")
  paid=$(realpath -e "${2:?Paid native After evidence directory}")
  sha=${3:?Pinned archived JPEG SHA-256}
  out=$(realpath -m "${4:?Fresh replay output directory}")
  repo="$base/ComfyArt"
  case "$out/" in "$base/"*|"$variant/"*|"$paid/"*) exit 2 ;; esac
  [[ "$sha" =~ ^[0-9a-f]{64}$ ]]
  test ! -e "$out"
  GIT_NO_LAZY_FETCH=1 "$python" -B "$variant/verify-once.py" "$repo"
  mkdir -m 700 "$out"
  fixture="$out/fixture"
  "$python" -B "$here/stage_case.py" "$variant" "$paid" "$fixture" "$sha"
fi
fee=$("$python" -B "$fixture/seedream_receipt.py" "$fixture/scenario.json" "$fixture/official-quote.json")
tmp=$(mktemp -d /dev/shm/comfyart-kigu-seedream-archived.XXXXXX)
trap 'rm -r -- "$tmp"' EXIT
mkdir -m 700 "$tmp/home"
cc -Wall -Wextra -shared -fPIC "$native/loopback.c" -o "$tmp/loopback.so" -ldl
cd "$repo"
env -i PATH="$PATH" HOME="$tmp/home" TMPDIR="$tmp" GATE=1 LD_PRELOAD="$tmp/loopback.so" \
  GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  POSTER_CHROMIUM="$chromium" KIGU_AFTER_MODE=simulate-release KIGU_AFTER_OUT="$out" \
  KIGU_RELEASE_QUOTE="$fixture/official-quote.json" KIGU_RELEASE_MARKER="$out/simulated-single-attempt.json" KIGU_MAX_USD="$fee" \
  KIGU_RAW_REPLAY=1 KIGU_RAW_FIXTURE="$fixture" \
  PYTHONPATH="$repo/tests:$repo:$here:$fixture:$native:$repo/..:$fence:$quote_fence${extra_python:+:$extra_python}" \
  "$python" "$native/playwright-replay.py" -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider \
  --basetemp="$tmp/pytest" --junitxml="$out/browser.xml" --tb=short "$here/test_archived_after.py" 2>&1 | tee "$out/browser.log"
